use hkdf::Hkdf;
use hmac::{Hmac, Mac};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    collections::HashSet,
    fmt,
    io::{self, BufRead, BufReader, Read, Seek, SeekFrom, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream},
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Arc, Mutex,
    },
    time::{Duration, Instant},
};
use subtle::ConstantTimeEq;
use windows_sys::Win32::Security::Cryptography::{
    BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG,
};
use zeroize::Zeroize;

type HmacSha256 = Hmac<Sha256>;

pub const HANDSHAKE_DOMAIN_PREFIX: &[u8] = b"ta-handshake-v2:";
pub const REQ_KEY_INFO_PREFIX: &str = "ta-session-v1-req:";
pub const RESP_KEY_INFO_PREFIX: &str = "ta-session-v1-resp:";
pub const REQ_MAC_DOMAIN: &str = "ta-req-v2";
pub const RESP_MAC_DOMAIN: &str = "ta-resp-v2";

const HEADER_SESSION: &str = "X-TA-Session";
const HEADER_COUNTER: &str = "X-TA-Counter";
const HEADER_BODY_SHA256: &str = "X-TA-Body-Sha256";
const HEADER_MAC: &str = "X-TA-Mac";
const HEADER_RESP_MAC: &str = "X-TA-Resp-Mac";

const MAX_HEADER_BYTES: usize = 16 * 1024;
const MAX_HANDSHAKE_BODY_BYTES: usize = 4 * 1024;
const MAX_RESPONSE_BODY_BYTES: usize = 32 * 1024 * 1024;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(5);
const SESSION_REUSE_TTL: Duration = Duration::from_secs(4 * 60);

pub trait ReadSeek: Read + Seek {}
impl<T: Read + Seek> ReadSeek for T {}

struct CachedSession {
    port: u16,
    keys: Arc<SessionKeys>,
    next_counter: Arc<AtomicU64>,
    created_at: Instant,
}

pub struct Secret {
    bytes: [u8; 32],
    cached_session: Mutex<Option<CachedSession>>,
}

impl Secret {
    pub fn generate() -> Result<Self, String> {
        Ok(Self {
            bytes: random_bytes_32()?,
            cached_session: Mutex::new(None),
        })
    }

    #[cfg(test)]
    pub fn from_bytes(bytes: [u8; 32]) -> Self {
        Self {
            bytes,
            cached_session: Mutex::new(None),
        }
    }

    pub fn write_hex_line<W: Write>(&self, writer: &mut W) -> io::Result<()> {
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let mut line = [0u8; 65];
        for (i, &b) in self.bytes.iter().enumerate() {
            line[2 * i] = HEX[(b >> 4) as usize];
            line[2 * i + 1] = HEX[(b & 0x0f) as usize];
        }
        line[64] = b'\n';
        let res = writer.write_all(&line).and_then(|_| writer.flush());
        line.zeroize();
        res
    }

    pub fn as_bytes(&self) -> &[u8; 32] {
        &self.bytes
    }

    fn invalidate_session(&self, session_id: &str) {
        if let Ok(mut guard) = self.cached_session.lock() {
            if guard
                .as_ref()
                .is_some_and(|s| s.keys.session_id == session_id)
            {
                *guard = None;
            }
        }
    }
}

impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Secret([REDACTED])")
    }
}

impl Drop for Secret {
    fn drop(&mut self) {
        self.bytes.zeroize();
        if let Ok(mut guard) = self.cached_session.lock() {
            *guard = None;
        }
    }
}

pub struct SessionKeys {
    pub session_id: String,
    pub req_key: [u8; 32],
    pub resp_key: [u8; 32],
}

impl Drop for SessionKeys {
    fn drop(&mut self) {
        self.req_key.zeroize();
        self.resp_key.zeroize();
    }
}

pub fn random_bytes_32() -> Result<[u8; 32], String> {
    let mut buf = [0u8; 32];
    let status = unsafe {
        BCryptGenRandom(
            std::ptr::null_mut(),
            buf.as_mut_ptr(),
            buf.len() as u32,
            BCRYPT_USE_SYSTEM_PREFERRED_RNG,
        )
    };
    if status != 0 {
        return Err(format!("CSPRNG failure (NTSTATUS 0x{status:08x})"));
    }
    Ok(buf)
}

pub fn encode_hex(bytes: &[u8]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = String::with_capacity(bytes.len() * 2);
    for &b in bytes {
        out.push(HEX[(b >> 4) as usize] as char);
        out.push(HEX[(b & 0x0f) as usize] as char);
    }
    out
}

pub fn decode_hex_32(hex: &str) -> Option<[u8; 32]> {
    if hex.len() != 64 {
        return None;
    }
    let bytes = hex.as_bytes();
    let mut out = [0u8; 32];
    for i in 0..32 {
        let hi = hex_nibble(bytes[2 * i])?;
        let lo = hex_nibble(bytes[2 * i + 1])?;
        out[i] = (hi << 4) | lo;
    }
    Some(out)
}

fn is_valid_hex_32_chars(s: &str) -> bool {
    s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit())
}

fn hex_nibble(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

pub fn normalize_content_type(ct: Option<&str>) -> String {
    ct.map(|s| s.trim().to_ascii_lowercase())
        .unwrap_or_default()
}

pub fn hmac_sha256(key: &[u8], message: &[u8]) -> [u8; 32] {
    let mut mac = HmacSha256::new_from_slice(key).expect("HMAC accepts any key size");
    mac.update(message);
    let result = mac.finalize().into_bytes();
    let mut out = [0u8; 32];
    out.copy_from_slice(&result);
    out
}

pub fn sha256_hex(data: &[u8]) -> String {
    let digest = Sha256::digest(data);
    encode_hex(&digest)
}

pub fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    a.len() == b.len() && bool::from(a.ct_eq(b))
}

pub fn derive_session_keys(
    secret: &[u8; 32],
    client_nonce: &[u8; 32],
    server_nonce: &[u8; 32],
    session_id: &str,
) -> SessionKeys {
    let mut salt = [0u8; 64];
    salt[..32].copy_from_slice(client_nonce);
    salt[32..].copy_from_slice(server_nonce);
    let hk = Hkdf::<Sha256>::new(Some(&salt), secret);
    salt.zeroize();

    let norm_sid = session_id.to_ascii_lowercase();
    let req_info = format!("{REQ_KEY_INFO_PREFIX}{norm_sid}");
    let resp_info = format!("{RESP_KEY_INFO_PREFIX}{norm_sid}");

    let mut req_key = [0u8; 32];
    let mut resp_key = [0u8; 32];
    hk.expand(req_info.as_bytes(), &mut req_key)
        .expect("32-byte HKDF output is always valid");
    hk.expand(resp_info.as_bytes(), &mut resp_key)
        .expect("32-byte HKDF output is always valid");

    SessionKeys {
        session_id: norm_sid,
        req_key,
        resp_key,
    }
}

pub fn compute_request_mac(
    req_key: &[u8; 32],
    method: &str,
    path_and_query: &str,
    content_type_norm: &str,
    counter: u64,
    body_sha256_hex: &str,
) -> [u8; 32] {
    let canonical = format!(
        "{REQ_MAC_DOMAIN}\n{method}\n{path_and_query}\n{content_type_norm}\n{counter}\n{}",
        body_sha256_hex.to_ascii_lowercase()
    );
    hmac_sha256(req_key, canonical.as_bytes())
}

pub fn compute_response_mac(
    resp_key: &[u8; 32],
    req_mac_hex: &str,
    status: u16,
    resp_body_sha256_hex: &str,
) -> [u8; 32] {
    let canonical = format!(
        "{RESP_MAC_DOMAIN}\n{}\n{status}\n{}",
        req_mac_hex.to_ascii_lowercase(),
        resp_body_sha256_hex.to_ascii_lowercase()
    );
    hmac_sha256(resp_key, canonical.as_bytes())
}

fn verify_response_mac(
    session: &SessionKeys,
    req_mac_hex: &str,
    status: u16,
    headers: &[(String, String)],
    body: &[u8],
) -> Result<(), String> {
    let mac_hex = headers
        .iter()
        .find(|(k, _)| k.eq_ignore_ascii_case(HEADER_RESP_MAC))
        .map(|(_, v)| v.as_str())
        .ok_or_else(|| "AUTH_FAILED: prova de autenticidade da resposta ausente".to_string())?;
    let provided = decode_hex_32(mac_hex)
        .ok_or_else(|| "AUTH_FAILED: prova de autenticidade da resposta malformada".to_string())?;
    let body_sha = sha256_hex(body);
    let mut expected = compute_response_mac(&session.resp_key, req_mac_hex, status, &body_sha);
    let valid = constant_time_eq(&provided, &expected);
    expected.zeroize();
    if !valid {
        return Err("AUTH_FAILED: assinatura da resposta do servidor local é inválida".into());
    }
    Ok(())
}

fn validate_http_token(value: &str, field: &str) -> Result<(), String> {
    if value.is_empty() || value.bytes().any(|b| b < 0x21 || b == 0x7f) {
        return Err(format!("Valor HTTP inválido em {field}"));
    }
    Ok(())
}

fn validate_header_value(value: &str, field: &str) -> Result<(), String> {
    if value.is_empty() || value.bytes().any(|b| b < 0x20 || b >= 0x7f) {
        return Err(format!("Valor HTTP inválido em {field}"));
    }
    Ok(())
}

fn sanitize_multipart_filename(value: &str) -> String {
    let cleaned: String = value
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-') {
                c
            } else {
                '_'
            }
        })
        .collect();
    let trimmed = cleaned.trim_matches('.');
    if trimmed.is_empty() {
        "tracking.json".to_string()
    } else {
        trimmed.to_string()
    }
}

struct DeadlineReader {
    inner: BufReader<TcpStream>,
    deadline: Instant,
}

impl DeadlineReader {
    fn new(inner: BufReader<TcpStream>, timeout: Duration) -> Self {
        Self {
            inner,
            deadline: Instant::now() + timeout,
        }
    }

    fn set_deadline(&mut self, timeout: Duration) {
        self.deadline = Instant::now() + timeout;
    }

    fn update_socket_timeout(&mut self) -> io::Result<()> {
        let now = Instant::now();
        if now >= self.deadline {
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                "Prazo total de leitura excedido",
            ));
        }
        let rem = self.deadline.saturating_duration_since(now);
        self.inner.get_mut().set_read_timeout(Some(rem))
    }

    fn get_mut(&mut self) -> &mut TcpStream {
        self.inner.get_mut()
    }
}

impl Read for DeadlineReader {
    fn read(&mut self, buf: &mut [u8]) -> io::Result<usize> {
        self.update_socket_timeout()?;
        self.inner.read(buf)
    }
}

impl BufRead for DeadlineReader {
    fn fill_buf(&mut self) -> io::Result<&[u8]> {
        if self.inner.buffer().is_empty() {
            self.update_socket_timeout()?;
        }
        self.inner.fill_buf()
    }

    fn consume(&mut self, amt: usize) {
        self.inner.consume(amt);
    }
}

pub struct HttpResponse {
    pub status: u16,
    pub body: Vec<u8>,
}

pub struct MultipartPart<'a> {
    pub name: &'a str,
    pub filename: Option<&'a str>,
    pub content_type: Option<&'a str>,
    pub content: MultipartContent<'a>,
}

pub enum MultipartContent<'a> {
    Bytes(&'a [u8]),
    Stream {
        reader: &'a mut dyn ReadSeek,
        len: u64,
    },
}

fn connect_and_authenticate_with_timeout(
    port: u16,
    secret: &Secret,
    handshake_timeout: Duration,
) -> Result<(DeadlineReader, SessionKeys), String> {
    let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT.min(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: falha ao conectar ao servidor local: {e}"))?;
    stream
        .set_read_timeout(Some(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: {e}"))?;
    stream
        .set_write_timeout(Some(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: {e}"))?;

    let client_nonce_bytes = random_bytes_32()?;
    let client_nonce_hex = encode_hex(&client_nonce_bytes);
    let req = format!(
        "GET /api/v1/handshake?nonce={client_nonce_hex} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: keep-alive\r\nAccept: application/json\r\n\r\n"
    );
    stream
        .write_all(req.as_bytes())
        .and_then(|_| stream.flush())
        .map_err(|e| format!("AUTH_FAILED: falha ao enviar desafio de autenticação: {e}"))?;

    let mut reader = DeadlineReader::new(BufReader::new(stream), handshake_timeout);
    let (status, headers, body) = read_http_response(&mut reader, MAX_HANDSHAKE_BODY_BYTES)
        .map_err(|e| format!("AUTH_FAILED: falha ao ler resposta de autenticação: {e}"))?;

    if (300..400).contains(&status) {
        return Err("AUTH_FAILED: redirecionamento não permitido na autenticação".into());
    }
    if status != 200 {
        return Err(format!(
            "AUTH_FAILED: servidor local recusou a autenticação (HTTP {status})"
        ));
    }
    if headers.iter().any(|(k, v)| {
        k.eq_ignore_ascii_case("connection") && v.to_ascii_lowercase().contains("close")
    }) {
        return Err("AUTH_FAILED: servidor local encerrou a conexão após o handshake".into());
    }

    let parsed: Value = serde_json::from_slice(&body)
        .map_err(|_| "AUTH_FAILED: resposta de autenticação inválida".to_string())?;
    let session_id = parsed
        .get("sessionId")
        .and_then(Value::as_str)
        .filter(|s| is_valid_hex_32_chars(s))
        .ok_or_else(|| "AUTH_FAILED: sessionId ausente ou malformado".to_string())?
        .to_ascii_lowercase();
    let server_nonce_hex = parsed
        .get("serverNonce")
        .and_then(Value::as_str)
        .ok_or_else(|| "AUTH_FAILED: serverNonce ausente".to_string())?
        .to_ascii_lowercase();
    let server_nonce_bytes = decode_hex_32(&server_nonce_hex)
        .ok_or_else(|| "AUTH_FAILED: serverNonce malformado".to_string())?;
    let hmac_hex = parsed
        .get("hmac")
        .and_then(Value::as_str)
        .ok_or_else(|| "AUTH_FAILED: prova de autenticação ausente".to_string())?;
    let received = decode_hex_32(hmac_hex)
        .ok_or_else(|| "AUTH_FAILED: prova de autenticação malformada".to_string())?;

    let payload = format!(
        "{}{client_nonce_hex}:{server_nonce_hex}:{session_id}",
        std::str::from_utf8(HANDSHAKE_DOMAIN_PREFIX).expect("valid utf8")
    );
    let mut expected = hmac_sha256(secret.as_bytes(), payload.as_bytes());
    let valid = constant_time_eq(&received, &expected);
    expected.zeroize();

    if !valid {
        return Err("AUTH_FAILED: identidade do servidor local não pôde ser verificada".into());
    }

    let keys = derive_session_keys(
        secret.as_bytes(),
        &client_nonce_bytes,
        &server_nonce_bytes,
        &session_id,
    );
    Ok((reader, keys))
}

fn acquire_session_and_connection(
    port: u16,
    secret: &Secret,
    timeout: Duration,
) -> Result<(DeadlineReader, Arc<SessionKeys>, u64), String> {
    let mut guard = secret
        .cached_session
        .lock()
        .map_err(|_| "AUTH_FAILED: estado interno da sessão corrompido".to_string())?;
    if let Some(cached) = guard.as_ref() {
        if cached.port == port && cached.created_at.elapsed() < SESSION_REUSE_TTL {
            let keys = Arc::clone(&cached.keys);
            let counter = cached.next_counter.fetch_add(1, Ordering::SeqCst);
            drop(guard);
            let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
            let stream = TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT.min(timeout))
                .map_err(|e| format!("AUTH_FAILED: falha ao conectar ao servidor local: {e}"))?;
            let reader = DeadlineReader::new(BufReader::new(stream), timeout);
            return Ok((reader, keys, counter));
        }
    }
    let (reader, keys) = connect_and_authenticate_with_timeout(port, secret, HANDSHAKE_TIMEOUT)?;
    let keys = Arc::new(keys);
    *guard = Some(CachedSession {
        port,
        keys: Arc::clone(&keys),
        next_counter: Arc::new(AtomicU64::new(2)),
        created_at: Instant::now(),
    });
    Ok((reader, keys, 1))
}

pub fn send_request(
    port: u16,
    secret: &Secret,
    method: &str,
    path_and_query: &str,
    content_type: Option<&str>,
    body: &[u8],
    timeout: Duration,
) -> Result<HttpResponse, String> {
    validate_http_token(method, "method")?;
    validate_http_token(path_and_query, "path_and_query")?;
    if !path_and_query.starts_with('/') {
        return Err("Caminho HTTP inválido".into());
    }
    if let Some(ct) = content_type {
        validate_header_value(ct, "content_type")?;
    }

    let can_reuse = body.is_empty();
    let mut retried = false;
    loop {
        let (mut reader, session, counter) = if can_reuse {
            acquire_session_and_connection(port, secret, timeout)?
        } else {
            // Sensitive body: always prove server identity on this exact TCP connection first
            let (r, keys) = connect_and_authenticate_with_timeout(port, secret, HANDSHAKE_TIMEOUT)?;
            (r, Arc::new(keys), 1)
        };
        reader.set_deadline(timeout);

        let ct_norm = normalize_content_type(content_type);
        let body_sha = sha256_hex(body);
        let mut req_mac = compute_request_mac(
            &session.req_key,
            method,
            path_and_query,
            &ct_norm,
            counter,
            &body_sha,
        );
        let req_mac_hex = encode_hex(&req_mac);
        req_mac.zeroize();

        {
            let stream = reader.get_mut();
            stream
                .set_read_timeout(Some(timeout))
                .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;
            stream
                .set_write_timeout(Some(timeout))
                .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;

            let mut header = format!(
                "{method} {path_and_query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: application/json\r\n{HEADER_SESSION}: {}\r\n{HEADER_COUNTER}: {counter}\r\n{HEADER_BODY_SHA256}: {body_sha}\r\n{HEADER_MAC}: {req_mac_hex}\r\n",
                session.session_id
            );
            if let Some(ct) = content_type {
                header.push_str(&format!("Content-Type: {ct}\r\n"));
            }
            if !body.is_empty() || matches!(method, "POST" | "PUT") {
                header.push_str(&format!("Content-Length: {}\r\n", body.len()));
            }
            header.push_str("\r\n");

            stream
                .write_all(header.as_bytes())
                .and_then(|_| {
                    if !body.is_empty() {
                        stream.write_all(body)?;
                    }
                    stream.flush()
                })
                .map_err(|e| format!("Falha ao enviar requisição ao servidor local: {e}"))?;
        }

        let (status, resp_headers, resp_body) =
            read_http_response(&mut reader, MAX_RESPONSE_BODY_BYTES)
                .map_err(|e| format!("Falha ao ler resposta do servidor local: {e}"))?;
        if (300..400).contains(&status) {
            return Err("Redirecionamento não permitido pelo servidor local".into());
        }
        if status == 401 {
            secret.invalidate_session(&session.session_id);
            if can_reuse && method == "GET" && !retried {
                retried = true;
                continue;
            }
            return Err("AUTH_FAILED: sessão expirada ou recusada pelo servidor local".into());
        }
        verify_response_mac(&session, &req_mac_hex, status, &resp_headers, &resp_body)?;
        return Ok(HttpResponse {
            status,
            body: resp_body,
        });
    }
}

fn update_length_prefixed(hasher: &mut Sha256, data: &[u8]) {
    hasher.update((data.len() as u64).to_be_bytes());
    if !data.is_empty() {
        hasher.update(data);
    }
}

pub fn compute_multipart_parts_sha256(
    parts: &mut [MultipartPart<'_>],
    cancelled: Option<&AtomicBool>,
) -> Result<String, String> {
    let mut seen = HashSet::with_capacity(parts.len());
    for part in parts.iter() {
        if !seen.insert(part.name) {
            return Err("Nome de parte duplicado no envio multipart".into());
        }
    }
    let mut order: Vec<usize> = (0..parts.len()).collect();
    order.sort_by(|&a, &b| parts[a].name.as_bytes().cmp(parts[b].name.as_bytes()));

    let mut hasher = Sha256::new();
    let mut buf = [0u8; 64 * 1024];
    for idx in order {
        let part = &mut parts[idx];
        update_length_prefixed(&mut hasher, part.name.as_bytes());
        let safe_filename = part
            .filename
            .map(sanitize_multipart_filename)
            .unwrap_or_default();
        update_length_prefixed(&mut hasher, safe_filename.as_bytes());
        let part_ct = normalize_content_type(part.content_type);
        update_length_prefixed(&mut hasher, part_ct.as_bytes());

        match &mut part.content {
            MultipartContent::Bytes(bytes) => {
                update_length_prefixed(&mut hasher, bytes);
            }
            MultipartContent::Stream { reader: src, len } => {
                hasher.update((*len).to_be_bytes());
                src.seek(SeekFrom::Start(0))
                    .map_err(|e| format!("Falha ao posicionar arquivo para hash: {e}"))?;
                let mut remaining = *len;
                while remaining > 0 {
                    if cancelled.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
                        return Err("CANCELLED".into());
                    }
                    let to_read = (remaining as usize).min(buf.len());
                    let n = src
                        .read(&mut buf[..to_read])
                        .map_err(|e| format!("Falha ao ler arquivo para hash: {e}"))?;
                    if n == 0 {
                        return Err("Arquivo terminou antes do tamanho esperado".into());
                    }
                    hasher.update(&buf[..n]);
                    remaining -= n as u64;
                }
                src.seek(SeekFrom::Start(0))
                    .map_err(|e| format!("Falha ao reposicionar arquivo após hash: {e}"))?;
            }
        }
    }
    Ok(encode_hex(&hasher.finalize()))
}

pub fn send_multipart(
    port: u16,
    secret: &Secret,
    path_and_query: &str,
    parts: &mut [MultipartPart<'_>],
    timeout: Duration,
    cancelled: Option<&AtomicBool>,
) -> Result<HttpResponse, String> {
    validate_http_token(path_and_query, "path_and_query")?;
    if !path_and_query.starts_with('/') {
        return Err("Caminho HTTP inválido".into());
    }
    if cancelled.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
        return Err("CANCELLED".into());
    }

    let boundary = format!(
        "----TaticAnalyticsBoundary{}",
        encode_hex(&random_bytes_32()?[..16])
    );

    let mut part_headers = Vec::with_capacity(parts.len());
    let mut total_len: u64 = 0;
    for part in parts.iter() {
        validate_http_token(part.name, "part.name")?;
        if let Some(ct) = part.content_type {
            validate_header_value(ct, "part.content_type")?;
        }
        let mut h = format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"{}\"",
            part.name
        );
        if let Some(filename) = part.filename {
            let safe_name = sanitize_multipart_filename(filename);
            h.push_str(&format!("; filename=\"{safe_name}\""));
        }
        h.push_str("\r\n");
        if let Some(ct) = part.content_type {
            h.push_str(&format!("Content-Type: {ct}\r\n"));
        }
        h.push_str("\r\n");
        let content_len = match &part.content {
            MultipartContent::Bytes(b) => b.len() as u64,
            MultipartContent::Stream { len, .. } => *len,
        };
        total_len = total_len
            .checked_add(h.len() as u64)
            .and_then(|n| n.checked_add(content_len))
            .and_then(|n| n.checked_add(2))
            .ok_or("Tamanho do envio multipart excede o limite")?;
        part_headers.push(h);
    }
    let epilogue = format!("--{boundary}--\r\n");
    total_len = total_len
        .checked_add(epilogue.len() as u64)
        .ok_or("Tamanho do envio multipart excede o limite")?;

    let body_sha = compute_multipart_parts_sha256(parts, cancelled)?;

    // Multipart uploads carry sensitive match data: always perform a fresh handshake on this connection
    let (mut reader, session_keys) =
        connect_and_authenticate_with_timeout(port, secret, HANDSHAKE_TIMEOUT)?;
    let session = Arc::new(session_keys);
    let counter: u64 = 1;
    reader.set_deadline(timeout);

    let content_type_header = format!("multipart/form-data; boundary={boundary}");
    let ct_norm = normalize_content_type(Some(&content_type_header));
    let mut req_mac = compute_request_mac(
        &session.req_key,
        "POST",
        path_and_query,
        &ct_norm,
        counter,
        &body_sha,
    );
    let req_mac_hex = encode_hex(&req_mac);
    req_mac.zeroize();

    {
        let stream = reader.get_mut();
        stream
            .set_read_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;
        stream
            .set_write_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;

        let req_header = format!(
            "POST {path_and_query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: application/json\r\n{HEADER_SESSION}: {}\r\n{HEADER_COUNTER}: {counter}\r\n{HEADER_BODY_SHA256}: {body_sha}\r\n{HEADER_MAC}: {req_mac_hex}\r\nContent-Type: {content_type_header}\r\nContent-Length: {total_len}\r\n\r\n",
            session.session_id
        );
        stream
            .write_all(req_header.as_bytes())
            .map_err(|e| format!("Falha ao enviar cabeçalho multipart: {e}"))?;

        let mut buf = [0u8; 64 * 1024];
        for (idx, part) in parts.iter_mut().enumerate() {
            if cancelled.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
                return Err("CANCELLED".into());
            }
            stream
                .write_all(part_headers[idx].as_bytes())
                .map_err(|e| format!("Falha ao enviar parte multipart: {e}"))?;
            match &mut part.content {
                MultipartContent::Bytes(bytes) => {
                    stream
                        .write_all(bytes)
                        .map_err(|e| format!("Falha ao enviar dados multipart: {e}"))?;
                }
                MultipartContent::Stream { reader: src, len } => {
                    let mut remaining = *len;
                    while remaining > 0 {
                        if cancelled.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
                            return Err("CANCELLED".into());
                        }
                        let to_read = (remaining as usize).min(buf.len());
                        let n = src
                            .read(&mut buf[..to_read])
                            .map_err(|e| format!("Falha ao ler arquivo para envio: {e}"))?;
                        if n == 0 {
                            return Err("Arquivo terminou antes do tamanho esperado".into());
                        }
                        stream.write_all(&buf[..n]).map_err(|e| {
                            format!("Falha ao enviar arquivo ao servidor local: {e}")
                        })?;
                        remaining -= n as u64;
                    }
                }
            }
            stream
                .write_all(b"\r\n")
                .map_err(|e| format!("Falha ao finalizar parte multipart: {e}"))?;
        }
        stream
            .write_all(epilogue.as_bytes())
            .and_then(|_| stream.flush())
            .map_err(|e| format!("Falha ao concluir envio multipart: {e}"))?;
    }

    let (status, resp_headers, resp_body) =
        read_http_response(&mut reader, MAX_RESPONSE_BODY_BYTES)
            .map_err(|e| format!("Falha ao ler resposta do servidor local: {e}"))?;
    if (300..400).contains(&status) {
        return Err("Redirecionamento não permitido pelo servidor local".into());
    }
    if status == 401 {
        secret.invalidate_session(&session.session_id);
    }
    verify_response_mac(&session, &req_mac_hex, status, &resp_headers, &resp_body)?;
    Ok(HttpResponse {
        status,
        body: resp_body,
    })
}

fn read_line_limited<R: BufRead>(reader: &mut R, remaining: &mut usize) -> io::Result<String> {
    let mut line = Vec::new();
    loop {
        let available = reader.fill_buf()?;
        if available.is_empty() {
            return Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "Conexão encerrada durante leitura de cabeçalhos",
            ));
        }
        if let Some(pos) = available.iter().position(|&b| b == b'\n') {
            let take = pos + 1;
            if take > *remaining {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "Cabeçalhos HTTP excedem o limite",
                ));
            }
            line.extend_from_slice(&available[..take]);
            reader.consume(take);
            *remaining -= take;
            break;
        } else {
            let take = available.len();
            if take > *remaining {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "Cabeçalhos HTTP excedem o limite",
                ));
            }
            line.extend_from_slice(available);
            reader.consume(take);
            *remaining -= take;
        }
    }
    String::from_utf8(line)
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "Cabeçalho HTTP não UTF-8"))
}

fn parse_strict_usize(val: &str) -> io::Result<usize> {
    if val.is_empty() || !val.bytes().all(|b| b.is_ascii_digit()) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Content-Length inválido",
        ));
    }
    val.parse::<usize>()
        .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "Content-Length inválido"))
}

fn read_http_response<R: BufRead>(
    reader: &mut R,
    max_body: usize,
) -> io::Result<(u16, Vec<(String, String)>, Vec<u8>)> {
    let mut remaining_headers = MAX_HEADER_BYTES;
    let status_line = read_line_limited(reader, &mut remaining_headers)?;
    let mut parts = status_line.trim_end_matches(['\r', '\n']).splitn(3, ' ');
    let version = parts.next().unwrap_or("");
    if !version.starts_with("HTTP/1.") {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Versão HTTP inválida",
        ));
    }
    let status: u16 = parts
        .next()
        .and_then(|s| s.parse().ok())
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "Status HTTP inválido"))?;
    if (100..200).contains(&status) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Resposta informacional 1xx não suportada",
        ));
    }

    let mut headers = Vec::new();
    let mut content_length: Option<usize> = None;
    let mut chunked = false;
    loop {
        let line = read_line_limited(reader, &mut remaining_headers)?;
        let trimmed = line.trim_end_matches(['\r', '\n']);
        if trimmed.is_empty() {
            break;
        }
        let (k, v) = trimmed.split_once(':').ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "Cabeçalho HTTP malformado")
        })?;
        if k.is_empty() || k.bytes().any(|b| b < 0x21 || b == 0x7f) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Nome de cabeçalho HTTP inválido",
            ));
        }
        let key = k.to_string();
        let val = v.trim().to_string();
        if key.eq_ignore_ascii_case("content-length") {
            let parsed = parse_strict_usize(&val)?;
            if content_length.is_some() {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidData,
                    "Cabeçalho Content-Length duplicado",
                ));
            }
            content_length = Some(parsed);
        } else if key.eq_ignore_ascii_case("transfer-encoding")
            && val.to_ascii_lowercase().contains("chunked")
        {
            chunked = true;
        }
        headers.push((key, val));
    }

    if chunked && content_length.is_some() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Cabeçalhos Transfer-Encoding e Content-Length conflitantes",
        ));
    }

    let body = if status == 204 || status == 304 {
        Vec::new()
    } else if chunked {
        read_chunked_body(reader, max_body)?
    } else if let Some(len) = content_length {
        if len > max_body {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Resposta excede o tamanho máximo permitido",
            ));
        }
        let mut buf = vec![0u8; len];
        reader.read_exact(&mut buf)?;
        buf
    } else {
        let mut buf = Vec::new();
        let mut limited = reader.take((max_body + 1) as u64);
        limited.read_to_end(&mut buf)?;
        if buf.len() > max_body {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Resposta excede o tamanho máximo permitido",
            ));
        }
        buf
    };

    Ok((status, headers, body))
}

fn read_chunked_body<R: BufRead>(reader: &mut R, max_body: usize) -> io::Result<Vec<u8>> {
    let mut out = Vec::new();
    let mut line_budget = MAX_HEADER_BYTES;
    loop {
        let line = read_line_limited(reader, &mut line_budget)?;
        let size_str = line
            .trim_end_matches(['\r', '\n'])
            .split(';')
            .next()
            .unwrap_or("")
            .trim();
        if size_str.is_empty() || !size_str.bytes().all(|b| b.is_ascii_hexdigit()) {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Tamanho de chunk inválido",
            ));
        }
        let size = usize::from_str_radix(size_str, 16)
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "Tamanho de chunk inválido"))?;
        if size == 0 {
            loop {
                let trailer = read_line_limited(reader, &mut line_budget)?;
                if trailer.trim_end_matches(['\r', '\n']).is_empty() {
                    break;
                }
            }
            break;
        }
        if out.len().saturating_add(size) > max_body {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Resposta chunked excede o tamanho máximo permitido",
            ));
        }
        let start = out.len();
        out.resize(start + size, 0);
        reader.read_exact(&mut out[start..])?;
        let mut crlf = [0u8; 2];
        reader.read_exact(&mut crlf)?;
        if &crlf != b"\r\n" {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "Delimitador CRLF ausente após chunk",
            ));
        }
    }
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{
        io::Cursor,
        net::TcpListener,
        sync::{
            atomic::{AtomicUsize, Ordering},
            Arc,
        },
        thread,
    };

    fn read_single_http_request(
        reader: &mut BufReader<TcpStream>,
    ) -> Option<(String, Vec<(String, String)>, Vec<u8>)> {
        let mut req_line = String::new();
        if reader.read_line(&mut req_line).ok()? == 0 {
            return None;
        }
        let mut content_len = 0usize;
        let mut headers = Vec::new();
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line).ok()? == 0 {
                return None;
            }
            if line == "\r\n" || line == "\n" {
                break;
            }
            if let Some((k, v)) = line.split_once(':') {
                let key = k.trim().to_string();
                let val = v.trim().to_string();
                if key.eq_ignore_ascii_case("content-length") {
                    content_len = val.parse().unwrap_or(0);
                }
                headers.push((key, val));
            }
        }
        let mut body = vec![0u8; content_len];
        if content_len > 0 {
            reader.read_exact(&mut body).ok()?;
        }
        Some((req_line, headers, body))
    }

    fn header_val<'a>(headers: &'a [(String, String)], name: &str) -> Option<&'a str> {
        headers
            .iter()
            .find(|(k, _)| k.eq_ignore_ascii_case(name))
            .map(|(_, v)| v.as_str())
    }

    fn answer_valid_handshake(
        reader: &mut BufReader<TcpStream>,
        secret_bytes: &[u8; 32],
    ) -> SessionKeys {
        let (first_line, _, _) = read_single_http_request(reader).unwrap();
        let client_nonce_hex = first_line
            .split("nonce=")
            .nth(1)
            .unwrap()
            .split_whitespace()
            .next()
            .unwrap()
            .to_string();
        let client_nonce = decode_hex_32(&client_nonce_hex).unwrap();
        let server_nonce = [0x99u8; 32];
        let server_nonce_hex = encode_hex(&server_nonce);
        let session_id = "0123456789abcdef0123456789abcdef";
        let payload = format!("ta-handshake-v2:{client_nonce_hex}:{server_nonce_hex}:{session_id}");
        let proof = encode_hex(&hmac_sha256(secret_bytes, payload.as_bytes()));
        let hs_body = format!(
            "{{\"sessionId\":\"{session_id}\",\"serverNonce\":\"{server_nonce_hex}\",\"hmac\":\"{proof}\"}}"
        );
        let hs_resp = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
            hs_body.len(),
            hs_body
        );
        reader.get_mut().write_all(hs_resp.as_bytes()).unwrap();
        reader.get_mut().flush().unwrap();
        derive_session_keys(secret_bytes, &client_nonce, &server_nonce, session_id)
    }

    fn write_signed_response(
        stream: &mut TcpStream,
        session: &SessionKeys,
        req_mac_hex: &str,
        status: u16,
        reason: &str,
        body: &str,
    ) {
        let body_sha = sha256_hex(body.as_bytes());
        let resp_mac = encode_hex(&compute_response_mac(
            &session.resp_key,
            req_mac_hex,
            status,
            &body_sha,
        ));
        let resp = format!(
            "HTTP/1.1 {status} {reason}\r\nContent-Type: application/json\r\n{HEADER_RESP_MAC}: {resp_mac}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
            body.len()
        );
        stream.write_all(resp.as_bytes()).unwrap();
        stream.flush().unwrap();
    }

    #[test]
    fn secret_debug_redacts_bytes() {
        let secret = Secret::from_bytes([0xAB; 32]);
        let dbg = format!("{secret:?}");
        assert_eq!(dbg, "Secret([REDACTED])");
        assert!(!dbg.contains("abab"));
    }

    #[test]
    fn kat_vectors_match_python_and_java() {
        let secret =
            decode_hex_32("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
                .unwrap();
        let client_nonce_hex = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
        let server_nonce_hex = "102132435465768798a9bacbdcedfe0f102132435465768798a9bacbdcedfe0f";
        let session_id = "0123456789abcdef0123456789abcdef";

        let hs_payload =
            format!("ta-handshake-v2:{client_nonce_hex}:{server_nonce_hex}:{session_id}");
        assert_eq!(
            encode_hex(&hmac_sha256(&secret, hs_payload.as_bytes())),
            "9d5f2762d6f6c882b35e92f9ea20477832bd12d1fb266a6a7203ef2ecdb702fa"
        );

        let keys = derive_session_keys(
            &secret,
            &decode_hex_32(client_nonce_hex).unwrap(),
            &decode_hex_32(server_nonce_hex).unwrap(),
            session_id,
        );
        assert_eq!(
            encode_hex(&keys.req_key),
            "e1bd805855c99ae8424aeff2e1f532cf7860d27e2575222c878081799a540b0e"
        );
        assert_eq!(
            encode_hex(&keys.resp_key),
            "64aeb923f0e65cdf099bbfac4abc74bb37e9fc60e698f154421070e397be643e"
        );

        let empty_sha = sha256_hex(b"");
        let req_mac = compute_request_mac(
            &keys.req_key,
            "GET",
            "/api/v1/analytics/players?matchId=42",
            "",
            1,
            &empty_sha,
        );
        let req_mac_hex = encode_hex(&req_mac);
        assert_eq!(
            req_mac_hex,
            "e475b8291bc509c503d1d92367ed442d1a0b77d71a0c5b0fee4c896a627cc6c5"
        );

        let resp_sha = sha256_hex(br#"{"ok":true}"#);
        let resp_mac = compute_response_mac(&keys.resp_key, &req_mac_hex, 200, &resp_sha);
        assert_eq!(
            encode_hex(&resp_mac),
            "88caf4c93878f5d2c811ef5d68774333675dce0c5b70d5d8420b46c6c8caf7de"
        );

        let mut parts = [
            MultipartPart {
                name: "metadata",
                filename: None,
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(br#"{"homeTeam":"A"}"#),
            },
            MultipartPart {
                name: "file",
                filename: Some("match.json"),
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(br#"{"frames":[]}"#),
            },
        ];
        assert_eq!(
            compute_multipart_parts_sha256(&mut parts, None).unwrap(),
            "631dd30bd4f5b711af1a1f7ec8904a22af6b770e5a21d97131f405003236d08d"
        );

        assert!(constant_time_eq(&req_mac, &req_mac));
        let mut altered = req_mac;
        altered[0] ^= 1;
        assert!(!constant_time_eq(&req_mac, &altered));
    }

    #[test]
    fn rejects_crlf_and_control_bytes_while_allowing_content_type_params() {
        let secret = Secret::from_bytes([0x11; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let port = listener.local_addr().unwrap().port();

        assert!(validate_header_value("application/json; charset=utf-8", "content_type").is_ok());

        for bad in ["GET\r", "GET\n", "GET\0", "GET ", "GET\t"] {
            let err = send_request(port, &secret, bad, "/ok", None, &[], Duration::from_secs(1))
                .err()
                .unwrap();
            assert!(err.contains("Valor HTTP inválido em method"));
        }
        for bad in [
            "application/json\r",
            "application/json\n",
            "application/json\0",
        ] {
            let err = send_request(
                port,
                &secret,
                "GET",
                "/ok",
                Some(bad),
                &[],
                Duration::from_secs(1),
            )
            .err()
            .unwrap();
            assert!(err.contains("Valor HTTP inválido em content_type"));
        }
    }

    #[test]
    fn valid_server_receives_signed_request_and_returns_signed_response() {
        let secret_bytes = [0x42u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            let session = answer_valid_handshake(&mut reader, &secret_bytes);

            let (second_line, headers, second_body) =
                read_single_http_request(&mut reader).unwrap();
            assert!(second_line.starts_with("PUT /api/v1/analytics/library/m1 HTTP/1.1"));
            assert_eq!(second_body, b"{\"homeTeam\":\"A\"}");
            let req_mac = header_val(&headers, HEADER_MAC).unwrap().to_string();
            let expected_mac = encode_hex(&compute_request_mac(
                &session.req_key,
                "PUT",
                "/api/v1/analytics/library/m1",
                "application/json; charset=utf-8",
                1,
                &sha256_hex(&second_body),
            ));
            assert_eq!(req_mac, expected_mac);
            write_signed_response(
                reader.get_mut(),
                &session,
                &req_mac,
                200,
                "OK",
                r#"{"id":"m1"}"#,
            );
        });

        let response = send_request(
            port,
            &secret,
            "PUT",
            "/api/v1/analytics/library/m1",
            Some("application/json; charset=utf-8"),
            br#"{"homeTeam":"A"}"#,
            Duration::from_secs(5),
        )
        .unwrap();
        assert_eq!(response.status, 200);
        assert_eq!(response.body, br#"{"id":"m1"}"#);
        server.join().unwrap();
    }

    #[test]
    fn concurrent_burst_reuses_single_session_without_rate_limit() {
        let secret_bytes = [0x51u8; 32];
        let secret = Arc::new(Secret::from_bytes(secret_bytes));
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let handshakes = Arc::new(AtomicUsize::new(0));
        let hs_clone = Arc::clone(&handshakes);

        let server = thread::spawn(move || {
            let mut active_session: Option<SessionKeys> = None;
            for _ in 0..25 {
                let (stream, _) = listener.accept().unwrap();
                let mut reader = BufReader::new(stream);
                let (line, headers, _) = read_single_http_request(&mut reader).unwrap();
                if line.starts_with("GET /api/v1/handshake") {
                    hs_clone.fetch_add(1, Ordering::SeqCst);
                    let client_nonce_hex = line
                        .split("nonce=")
                        .nth(1)
                        .unwrap()
                        .split_whitespace()
                        .next()
                        .unwrap()
                        .to_string();
                    let client_nonce = decode_hex_32(&client_nonce_hex).unwrap();
                    let server_nonce = [0x99u8; 32];
                    let server_nonce_hex = encode_hex(&server_nonce);
                    let session_id = "0123456789abcdef0123456789abcdef";
                    let payload = format!(
                        "ta-handshake-v2:{client_nonce_hex}:{server_nonce_hex}:{session_id}"
                    );
                    let proof = encode_hex(&hmac_sha256(&secret_bytes, payload.as_bytes()));
                    let hs_body = format!(
                        "{{\"sessionId\":\"{session_id}\",\"serverNonce\":\"{server_nonce_hex}\",\"hmac\":\"{proof}\"}}"
                    );
                    let hs_resp = format!(
                        "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
                        hs_body.len(),
                        hs_body
                    );
                    reader.get_mut().write_all(hs_resp.as_bytes()).unwrap();
                    reader.get_mut().flush().unwrap();
                    let session = derive_session_keys(
                        &secret_bytes,
                        &client_nonce,
                        &server_nonce,
                        session_id,
                    );

                    let (_, req_headers, _) = read_single_http_request(&mut reader).unwrap();
                    let req_mac = header_val(&req_headers, HEADER_MAC).unwrap().to_string();
                    write_signed_response(reader.get_mut(), &session, &req_mac, 200, "OK", "[]");
                    active_session = Some(session);
                } else {
                    let session = active_session.as_ref().expect("session established");
                    let req_mac = header_val(&headers, HEADER_MAC).unwrap().to_string();
                    write_signed_response(reader.get_mut(), session, &req_mac, 200, "OK", "[]");
                }
            }
        });

        let mut handles = Vec::new();
        for _ in 0..25 {
            let s = Arc::clone(&secret);
            handles.push(thread::spawn(move || {
                let r = send_request(
                    port,
                    &s,
                    "GET",
                    "/api/v1/analytics/players",
                    None,
                    &[],
                    Duration::from_secs(5),
                )
                .unwrap();
                assert_eq!(r.status, 200);
            }));
        }
        for h in handles {
            h.join().unwrap();
        }
        server.join().unwrap();
        assert_eq!(
            handshakes.load(Ordering::SeqCst),
            1,
            "25 concurrent requests must share a single handshake"
        );
    }

    #[test]
    fn rejects_reused_valid_response_mac_for_different_request() {
        let secret_bytes = [0x91u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            // Request 1: legitimate response
            let (stream1, _) = listener.accept().unwrap();
            let mut reader1 = BufReader::new(stream1);
            let session = answer_valid_handshake(&mut reader1, &secret_bytes);
            let (_, headers1, _) = read_single_http_request(&mut reader1).unwrap();
            let req_mac1 = header_val(&headers1, HEADER_MAC).unwrap().to_string();
            write_signed_response(
                reader1.get_mut(),
                &session,
                &req_mac1,
                200,
                "OK",
                r#"{"v":1}"#,
            );

            // Request 2: replay the exact valid response MAC from Request 1!
            let (stream2, _) = listener.accept().unwrap();
            let mut reader2 = BufReader::new(stream2);
            let _ = read_single_http_request(&mut reader2).unwrap();
            write_signed_response(
                reader2.get_mut(),
                &session,
                &req_mac1,
                200,
                "OK",
                r#"{"v":1}"#,
            );
        });

        let r1 = send_request(
            port,
            &secret,
            "GET",
            "/api/v1/analytics/players",
            None,
            &[],
            Duration::from_secs(5),
        )
        .unwrap();
        assert_eq!(r1.status, 200);

        let err2 = send_request(
            port,
            &secret,
            "GET",
            "/api/v1/analytics/players",
            None,
            &[],
            Duration::from_secs(5),
        )
        .err()
        .expect("reused response MAC from request 1 must be rejected for request 2");
        assert!(err2.contains("AUTH_FAILED:"), "unexpected error: {err2}");
        server.join().unwrap();
    }

    #[test]
    fn send_multipart_succeeds_and_matches_content_length_and_framing() {
        let secret_bytes = [0x55u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            let session = answer_valid_handshake(&mut reader, &secret_bytes);

            let (line, headers, body) = read_single_http_request(&mut reader).unwrap();
            assert!(line.starts_with("POST /api/v1/analytics/library HTTP/1.1"));
            let req_mac = header_val(&headers, HEADER_MAC).unwrap().to_string();
            let text = String::from_utf8(body).unwrap();
            let boundary = text.lines().next().unwrap().strip_prefix("--").unwrap();
            assert!(text.ends_with(&format!("--{boundary}--\r\n")));
            assert!(text.contains("name=\"file\"; filename=\"match.json\""));

            write_signed_response(
                reader.get_mut(),
                &session,
                &req_mac,
                201,
                "Created",
                r#"{"created":true}"#,
            );
        });

        let mut file_cursor = Cursor::new(b"{\"frames\":[]}".to_vec());
        let mut parts = [
            MultipartPart {
                name: "file",
                filename: Some("match.json"),
                content_type: Some("application/json"),
                content: MultipartContent::Stream {
                    reader: &mut file_cursor,
                    len: 13,
                },
            },
            MultipartPart {
                name: "metadata",
                filename: None,
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(br#"{"homeTeam":"A"}"#),
            },
        ];
        let resp = send_multipart(
            port,
            &secret,
            "/api/v1/analytics/library",
            &mut parts,
            Duration::from_secs(5),
            None,
        )
        .unwrap();
        assert_eq!(resp.status, 201);
        assert_eq!(resp.body, br#"{"created":true}"#);
        server.join().unwrap();
    }

    #[test]
    fn relaying_fake_listener_cannot_produce_accepted_response() {
        let secret_bytes = [0x88u8; 32];
        let secret = Secret::from_bytes(secret_bytes);

        let real_listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let real_port = real_listener.local_addr().unwrap().port();
        let real_server = thread::spawn(move || {
            let (stream, _) = real_listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            let _session = answer_valid_handshake(&mut reader, &secret_bytes);
        });

        let relay_listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let relay_port = relay_listener.local_addr().unwrap().port();
        let relay_server = thread::spawn(move || {
            let (client_stream, _) = relay_listener.accept().unwrap();
            let mut client_reader = BufReader::new(client_stream);
            let (hs_line, _, _) = read_single_http_request(&mut client_reader).unwrap();

            let mut real_stream =
                TcpStream::connect(SocketAddr::from((Ipv4Addr::LOCALHOST, real_port))).unwrap();
            let fwd_req =
                format!("{hs_line}Host: 127.0.0.1:{real_port}\r\nConnection: keep-alive\r\n\r\n");
            real_stream.write_all(fwd_req.as_bytes()).unwrap();
            real_stream.flush().unwrap();
            let mut real_reader = BufReader::new(real_stream);
            let (status, _, hs_body) = read_http_response(&mut real_reader, 4096).unwrap();
            assert_eq!(status, 200);

            let hs_resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n",
                hs_body.len()
            );
            client_reader
                .get_mut()
                .write_all(hs_resp.as_bytes())
                .unwrap();
            client_reader.get_mut().write_all(&hs_body).unwrap();
            client_reader.get_mut().flush().unwrap();

            let _ = read_single_http_request(&mut client_reader).unwrap();
            let forged_body = r#"{"forged":true}"#;
            let forged_mac = "0".repeat(64);
            let forged_resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n{HEADER_RESP_MAC}: {forged_mac}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{forged_body}",
                forged_body.len()
            );
            let _ = client_reader.get_mut().write_all(forged_resp.as_bytes());
        });

        let err = send_request(
            relay_port,
            &secret,
            "GET",
            "/api/v1/analytics/players",
            None,
            &[],
            Duration::from_secs(5),
        )
        .err()
        .expect("forged response from relay must be rejected");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        relay_server.join().unwrap();
        real_server.join().unwrap();
    }

    #[test]
    fn fake_listener_wrong_hmac_receives_zero_match_body_bytes() {
        let secret = Secret::from_bytes([0x11u8; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let leaked_bytes = Arc::new(AtomicUsize::new(0));
        let leaked_clone = Arc::clone(&leaked_bytes);

        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            stream
                .set_read_timeout(Some(Duration::from_millis(500)))
                .unwrap();
            let mut reader = BufReader::new(stream);
            let _ = read_single_http_request(&mut reader).unwrap();
            let fake_hmac = "0".repeat(64);
            let fake_sn = "1".repeat(64);
            let fake_sid = "a".repeat(32);
            let body = format!(
                "{{\"sessionId\":\"{fake_sid}\",\"serverNonce\":\"{fake_sn}\",\"hmac\":\"{fake_hmac}\"}}"
            );
            let resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
                body.len(),
                body
            );
            reader.get_mut().write_all(resp.as_bytes()).unwrap();
            reader.get_mut().flush().unwrap();

            let mut extra = Vec::new();
            let _ = reader.read_to_end(&mut extra);
            leaked_clone.store(extra.len(), Ordering::SeqCst);
        });

        let mut payload = Cursor::new(b"SENSITIVE_MATCH_JSON_PAYLOAD".to_vec());
        let mut parts = [MultipartPart {
            name: "file",
            filename: Some("tracking.json"),
            content_type: Some("application/json"),
            content: MultipartContent::Stream {
                reader: &mut payload,
                len: 28,
            },
        }];
        let err = send_multipart(
            port,
            &secret,
            "/api/v1/analytics/library",
            &mut parts,
            Duration::from_secs(5),
            None,
        )
        .err()
        .expect("fake listener must be rejected");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        server.join().unwrap();
        assert_eq!(
            leaked_bytes.load(Ordering::SeqCst),
            0,
            "zero body bytes may reach a fake listener"
        );
    }

    #[test]
    fn sanitizes_non_ascii_and_backslash_multipart_filenames_consistently() {
        assert_eq!(sanitize_multipart_filename("João.json"), "Jo_o.json");
        assert_eq!(
            sanitize_multipart_filename("partida_são_paulo.json"),
            "partida_s_o_paulo.json"
        );
        assert_eq!(
            sanitize_multipart_filename(r"C:\dir\match.json"),
            "C__dir_match.json"
        );
        assert_eq!(sanitize_multipart_filename("..."), "tracking.json");
    }

    #[test]
    fn second_request_with_body_to_fake_listener_sends_zero_body_bytes() {
        let secret_bytes = [0x61u8; 32];
        let secret = Secret::from_bytes(secret_bytes);

        // 1st request: valid GET establishes a cached session
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let leaked_bytes = Arc::new(AtomicUsize::new(0));
        let leaked_clone = Arc::clone(&leaked_bytes);

        let server = thread::spawn(move || {
            // Connection 1: valid handshake + GET
            let (stream1, _) = listener.accept().unwrap();
            let mut reader1 = BufReader::new(stream1);
            let session = answer_valid_handshake(&mut reader1, &secret_bytes);
            let (_, headers1, _) = read_single_http_request(&mut reader1).unwrap();
            let req_mac1 = header_val(&headers1, HEADER_MAC).unwrap().to_string();
            write_signed_response(reader1.get_mut(), &session, &req_mac1, 200, "OK", "[]");

            // Connection 2: fake listener (invalid handshake) must receive ZERO body bytes!
            let (stream2, _) = listener.accept().unwrap();
            stream2
                .set_read_timeout(Some(Duration::from_millis(500)))
                .unwrap();
            let mut reader2 = BufReader::new(stream2);
            let (hs_line, _, _) = read_single_http_request(&mut reader2).unwrap();
            assert!(
                hs_line.starts_with("GET /api/v1/handshake"),
                "body-bearing request must perform fresh handshake, got: {hs_line}"
            );
            let fake_body = format!(
                "{{\"sessionId\":\"{}\",\"serverNonce\":\"{}\",\"hmac\":\"{}\"}}",
                "a".repeat(32),
                "1".repeat(64),
                "0".repeat(64)
            );
            let resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
                fake_body.len(),
                fake_body
            );
            reader2.get_mut().write_all(resp.as_bytes()).unwrap();
            reader2.get_mut().flush().unwrap();

            let mut extra = Vec::new();
            let _ = reader2.read_to_end(&mut extra);
            leaked_clone.store(extra.len(), Ordering::SeqCst);
        });

        let r1 = send_request(
            port,
            &secret,
            "GET",
            "/api/v1/analytics/players",
            None,
            &[],
            Duration::from_secs(5),
        )
        .unwrap();
        assert_eq!(r1.status, 200);

        let err2 = send_request(
            port,
            &secret,
            "PUT",
            "/api/v1/analytics/library/m1",
            Some("application/json"),
            b"SENSITIVE_METADATA_BODY",
            Duration::from_secs(5),
        )
        .err()
        .expect("fake listener on 2nd request must be rejected");
        assert!(err2.contains("AUTH_FAILED:"), "unexpected error: {err2}");
        server.join().unwrap();
        assert_eq!(
            leaked_bytes.load(Ordering::SeqCst),
            0,
            "zero body bytes may reach a fake listener even after a prior valid session"
        );
    }

    #[test]
    fn forged_401_on_delete_is_not_retried() {
        let secret_bytes = [0x62u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let delete_count = Arc::new(AtomicUsize::new(0));
        let delete_clone = Arc::clone(&delete_count);

        let server = thread::spawn(move || {
            let (stream1, _) = listener.accept().unwrap();
            let mut reader1 = BufReader::new(stream1);
            let session = answer_valid_handshake(&mut reader1, &secret_bytes);
            let (_, headers1, _) = read_single_http_request(&mut reader1).unwrap();
            let req_mac1 = header_val(&headers1, HEADER_MAC).unwrap().to_string();
            write_signed_response(reader1.get_mut(), &session, &req_mac1, 200, "OK", "[]");

            // DELETE reuses the cached session; answer with an unsigned 401.
            let (stream2, _) = listener.accept().unwrap();
            let mut reader2 = BufReader::new(stream2);
            let (line, _, _) = read_single_http_request(&mut reader2).unwrap();
            assert!(line.starts_with("DELETE "), "unexpected request: {line}");
            delete_clone.fetch_add(1, Ordering::SeqCst);
            reader2
                .get_mut()
                .write_all(
                    b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n",
                )
                .unwrap();
            reader2.get_mut().flush().unwrap();

            // A retry would open another connection within the window.
            listener.set_nonblocking(true).unwrap();
            let deadline = Instant::now() + Duration::from_millis(500);
            while Instant::now() < deadline {
                if let Ok((stream3, _)) = listener.accept() {
                    stream3.set_nonblocking(false).unwrap();
                    let mut reader3 = BufReader::new(stream3);
                    if read_single_http_request(&mut reader3).is_some() {
                        delete_clone.fetch_add(1, Ordering::SeqCst);
                    }
                    break;
                }
                thread::sleep(Duration::from_millis(20));
            }
        });

        send_request(
            port,
            &secret,
            "GET",
            "/api/v1/analytics/players",
            None,
            &[],
            Duration::from_secs(5),
        )
        .unwrap();
        let err = send_request(
            port,
            &secret,
            "DELETE",
            "/api/v1/analytics/library/m1",
            None,
            &[],
            Duration::from_secs(5),
        )
        .err()
        .expect("401 must be an error");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        server.join().unwrap();
        assert_eq!(
            delete_count.load(Ordering::SeqCst),
            1,
            "DELETE must not be repeated after 401"
        );
    }

    #[test]
    fn slow_drip_handshake_hits_overall_deadline() {
        let secret = Secret::from_bytes([0x66; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            let mut buf = [0u8; 256];
            let _ = stream.read(&mut buf);
            for b in b"HTTP/1.1 200 OK\r\nContent-Length: 80\r\n\r\n" {
                if stream.write_all(&[*b]).is_err() {
                    break;
                }
                let _ = stream.flush();
                thread::sleep(Duration::from_millis(60));
            }
        });
        let start = Instant::now();
        let err = connect_and_authenticate_with_timeout(port, &secret, Duration::from_millis(300))
            .err()
            .expect("slow drip must time out");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        assert!(start.elapsed() < Duration::from_secs(2));
        server.join().unwrap();
    }
}
