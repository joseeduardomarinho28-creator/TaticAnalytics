use serde_json::Value;
use sha2::{Digest, Sha256};
use std::{
    fmt,
    io::{self, BufRead, BufReader, Read, Write},
    net::{Ipv4Addr, SocketAddr, TcpStream},
    sync::atomic::{compiler_fence, AtomicBool, Ordering},
    time::{Duration, Instant},
};
use windows_sys::Win32::Security::Cryptography::{
    BCryptGenRandom, BCRYPT_USE_SYSTEM_PREFERRED_RNG,
};

pub const HANDSHAKE_PREFIX: &[u8] = b"ta-handshake-v1";
const MAX_HEADER_BYTES: usize = 16 * 1024;
const MAX_HANDSHAKE_BODY_BYTES: usize = 4 * 1024;
const MAX_RESPONSE_BODY_BYTES: usize = 32 * 1024 * 1024;
const CONNECT_TIMEOUT: Duration = Duration::from_secs(5);
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(5);

pub struct Secret([u8; 32]);

impl Secret {
    pub fn generate() -> Result<Self, String> {
        Ok(Self(random_bytes_32()?))
    }

    #[cfg(test)]
    pub fn from_bytes(bytes: [u8; 32]) -> Self {
        Self(bytes)
    }

    pub fn write_hex_line<W: Write>(&self, writer: &mut W) -> io::Result<()> {
        const HEX: &[u8; 16] = b"0123456789abcdef";
        let mut line = [0u8; 65];
        for (i, &b) in self.0.iter().enumerate() {
            line[2 * i] = HEX[(b >> 4) as usize];
            line[2 * i + 1] = HEX[(b & 0x0f) as usize];
        }
        line[64] = b'\n';
        let res = writer.write_all(&line).and_then(|_| writer.flush());
        zeroize(&mut line);
        res
    }

    pub fn as_bytes(&self) -> &[u8; 32] {
        &self.0
    }
}

impl fmt::Debug for Secret {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("Secret([REDACTED])")
    }
}

impl Drop for Secret {
    fn drop(&mut self) {
        zeroize(&mut self.0);
    }
}

pub fn zeroize(bytes: &mut [u8]) {
    for b in bytes.iter_mut() {
        unsafe { std::ptr::write_volatile(b, 0) };
    }
    compiler_fence(Ordering::SeqCst);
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

fn hex_nibble(b: u8) -> Option<u8> {
    match b {
        b'0'..=b'9' => Some(b - b'0'),
        b'a'..=b'f' => Some(b - b'a' + 10),
        b'A'..=b'F' => Some(b - b'A' + 10),
        _ => None,
    }
}

pub fn hmac_sha256(key: &[u8; 32], message: &[u8]) -> [u8; 32] {
    let mut key_block = [0u8; 64];
    key_block[..32].copy_from_slice(key);

    let mut ipad = [0x36u8; 64];
    let mut opad = [0x5cu8; 64];
    for i in 0..64 {
        ipad[i] ^= key_block[i];
        opad[i] ^= key_block[i];
    }

    let mut inner_hasher = Sha256::new();
    inner_hasher.update(ipad);
    inner_hasher.update(message);
    let mut inner = [0u8; 32];
    inner.copy_from_slice(&inner_hasher.finalize());

    let mut outer_hasher = Sha256::new();
    outer_hasher.update(opad);
    outer_hasher.update(inner);
    let mut out = [0u8; 32];
    out.copy_from_slice(&outer_hasher.finalize());

    zeroize(&mut key_block);
    zeroize(&mut ipad);
    zeroize(&mut opad);
    zeroize(&mut inner);
    out
}

pub fn constant_time_eq(a: &[u8], b: &[u8]) -> bool {
    if a.len() != b.len() {
        return false;
    }
    let mut diff = 0u8;
    for (&x, &y) in a.iter().zip(b.iter()) {
        diff |= x ^ y;
    }
    diff == 0
}

fn validate_http_token(value: &str, field: &str) -> Result<(), String> {
    if value.is_empty() || value.bytes().any(|b| b < 0x21 || b == 0x7f) {
        return Err(format!("Valor HTTP inválido em {field}"));
    }
    Ok(())
}

fn validate_filename(value: &str) -> Result<(), String> {
    if value.bytes().any(|b| b == b'\r' || b == b'\n' || b == 0) {
        return Err("Nome de arquivo inválido no envio multipart".into());
    }
    Ok(())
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
    Stream { reader: &'a mut dyn Read, len: u64 },
}

fn connect_and_authenticate_with_timeout(
    port: u16,
    secret: &Secret,
    handshake_timeout: Duration,
) -> Result<DeadlineReader, String> {
    let addr = SocketAddr::from((Ipv4Addr::LOCALHOST, port));
    let mut stream = TcpStream::connect_timeout(&addr, CONNECT_TIMEOUT.min(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: falha ao conectar ao servidor local: {e}"))?;
    stream
        .set_read_timeout(Some(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: {e}"))?;
    stream
        .set_write_timeout(Some(handshake_timeout))
        .map_err(|e| format!("AUTH_FAILED: {e}"))?;

    let nonce_bytes = random_bytes_32()?;
    let nonce_hex = encode_hex(&nonce_bytes);
    let req = format!(
        "GET /api/v1/handshake?nonce={nonce_hex} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: keep-alive\r\nAccept: application/json\r\n\r\n"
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
    let hmac_hex = parsed
        .get("hmac")
        .and_then(Value::as_str)
        .ok_or_else(|| "AUTH_FAILED: prova de autenticação ausente".to_string())?;
    let received = decode_hex_32(hmac_hex)
        .ok_or_else(|| "AUTH_FAILED: prova de autenticação malformada".to_string())?;

    let mut msg = Vec::with_capacity(HANDSHAKE_PREFIX.len() + nonce_hex.len());
    msg.extend_from_slice(HANDSHAKE_PREFIX);
    msg.extend_from_slice(nonce_hex.as_bytes());
    let mut expected = hmac_sha256(secret.as_bytes(), &msg);
    let valid = constant_time_eq(&received, &expected);
    zeroize(&mut expected);

    if !valid {
        return Err("AUTH_FAILED: identidade do servidor local não pôde ser verificada".into());
    }

    Ok(reader)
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
        validate_http_token(ct, "content_type")?;
    }

    let mut reader = connect_and_authenticate_with_timeout(port, secret, HANDSHAKE_TIMEOUT)?;
    reader.set_deadline(timeout);
    {
        let stream = reader.get_mut();
        stream
            .set_read_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;
        stream
            .set_write_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;

        let mut header = format!(
            "{method} {path_and_query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: application/json\r\n"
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

    let (status, _, resp_body) = read_http_response(&mut reader, MAX_RESPONSE_BODY_BYTES)
        .map_err(|e| format!("Falha ao ler resposta do servidor local: {e}"))?;
    if (300..400).contains(&status) {
        return Err("Redirecionamento não permitido pelo servidor local".into());
    }
    Ok(HttpResponse {
        status,
        body: resp_body,
    })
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
            validate_http_token(ct, "part.content_type")?;
        }
        let mut h = format!(
            "--{boundary}\r\nContent-Disposition: form-data; name=\"{}\"",
            part.name
        );
        if let Some(filename) = part.filename {
            validate_filename(filename)?;
            let safe_name = filename.replace('"', "_");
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

    let mut reader = connect_and_authenticate_with_timeout(port, secret, HANDSHAKE_TIMEOUT)?;
    reader.set_deadline(timeout);
    {
        let stream = reader.get_mut();
        stream
            .set_read_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;
        stream
            .set_write_timeout(Some(timeout))
            .map_err(|e| format!("Falha ao configurar timeout: {e}"))?;

        let req_header = format!(
            "POST {path_and_query} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\nAccept: application/json\r\nContent-Type: multipart/form-data; boundary={boundary}\r\nContent-Length: {total_len}\r\n\r\n"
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

    let (status, _, resp_body) = read_http_response(&mut reader, MAX_RESPONSE_BODY_BYTES)
        .map_err(|e| format!("Falha ao ler resposta do servidor local: {e}"))?;
    if (300..400).contains(&status) {
        return Err("Redirecionamento não permitido pelo servidor local".into());
    }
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

    fn read_single_http_request(reader: &mut BufReader<TcpStream>) -> Option<(String, Vec<u8>)> {
        let mut req_line = String::new();
        if reader.read_line(&mut req_line).ok()? == 0 {
            return None;
        }
        let mut content_len = 0usize;
        loop {
            let mut line = String::new();
            if reader.read_line(&mut line).ok()? == 0 {
                return None;
            }
            if line == "\r\n" || line == "\n" {
                break;
            }
            if let Some((k, v)) = line.split_once(':') {
                if k.trim().eq_ignore_ascii_case("content-length") {
                    content_len = v.trim().parse().unwrap_or(0);
                }
            }
        }
        let mut body = vec![0u8; content_len];
        if content_len > 0 {
            reader.read_exact(&mut body).ok()?;
        }
        Some((req_line, body))
    }

    fn answer_valid_handshake(reader: &mut BufReader<TcpStream>, secret_bytes: &[u8; 32]) {
        let (first_line, _) = read_single_http_request(reader).unwrap();
        let nonce = first_line
            .split("nonce=")
            .nth(1)
            .unwrap()
            .split_whitespace()
            .next()
            .unwrap()
            .to_string();
        let mut msg = Vec::new();
        msg.extend_from_slice(HANDSHAKE_PREFIX);
        msg.extend_from_slice(nonce.as_bytes());
        let proof = encode_hex(&hmac_sha256(secret_bytes, &msg));
        let hs_body = format!("{{\"hmac\":\"{proof}\"}}");
        let hs_resp = format!(
            "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: keep-alive\r\n\r\n{}",
            hs_body.len(),
            hs_body
        );
        reader.get_mut().write_all(hs_resp.as_bytes()).unwrap();
        reader.get_mut().flush().unwrap();
    }

    #[test]
    fn secret_debug_redacts_bytes() {
        let secret = Secret::from_bytes([0xAB; 32]);
        let dbg = format!("{secret:?}");
        assert_eq!(dbg, "Secret([REDACTED])");
        assert!(!dbg.contains("abab"));
    }

    #[test]
    fn hmac_matches_known_answer_vector_shared_with_java() {
        let secret =
            decode_hex_32("000102030405060708090a0b0c0d0e0f101112131415161718191a1b1c1d1e1f")
                .unwrap();
        let nonce = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f90";
        let mut msg = Vec::new();
        msg.extend_from_slice(HANDSHAKE_PREFIX);
        msg.extend_from_slice(nonce.as_bytes());
        let mac = hmac_sha256(&secret, &msg);
        assert_eq!(
            encode_hex(&mac),
            "5f509fc1038f3d15e424e4dee7a6341fc18edd188504b423989b40dd1821e3de"
        );
        assert!(constant_time_eq(&mac, &mac));
        let mut altered = mac;
        altered[0] ^= 1;
        assert!(!constant_time_eq(&mac, &altered));
    }

    #[test]
    fn rejects_crlf_and_control_bytes_in_request_fields() {
        let secret = Secret::from_bytes([0x11; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let port = listener.local_addr().unwrap().port();

        let assert_token_rejected = |res: Result<HttpResponse, String>, expected_field: &str| {
            let err = res.err().expect("expected validation error");
            assert!(
                err.contains(&format!("Valor HTTP inválido em {expected_field}")),
                "expected validation error for {expected_field}, got: {err}"
            );
            assert!(
                !err.contains("AUTH_FAILED"),
                "must fail before connecting, got: {err}"
            );
        };

        for bad in ["GET\r", "GET\n", "GET\0", "GET ", "GET\t"] {
            assert_token_rejected(
                send_request(port, &secret, bad, "/ok", None, &[], Duration::from_secs(1)),
                "method",
            );
        }
        for bad in ["/ok\r", "/ok\n", "/ok\0", "/has space", "/has\ttab"] {
            assert_token_rejected(
                send_request(port, &secret, "GET", bad, None, &[], Duration::from_secs(1)),
                "path_and_query",
            );
        }
        for bad in [
            "application/json\r",
            "application/json\n",
            "application/json\0",
            "application/json ",
            "application/json\t",
        ] {
            assert_token_rejected(
                send_request(
                    port,
                    &secret,
                    "GET",
                    "/ok",
                    Some(bad),
                    &[],
                    Duration::from_secs(1),
                ),
                "content_type",
            );
        }
        for bad in ["file\r", "file\n", "file\0", "file ", "file\t"] {
            let mut parts = [MultipartPart {
                name: bad,
                filename: None,
                content_type: None,
                content: MultipartContent::Bytes(b"a"),
            }];
            assert_token_rejected(
                send_multipart(
                    port,
                    &secret,
                    "/ok",
                    &mut parts,
                    Duration::from_secs(1),
                    None,
                ),
                "part.name",
            );
        }
        for bad in [
            "application/json\r",
            "application/json\n",
            "application/json\0",
            "application/json ",
            "application/json\t",
        ] {
            let mut parts = [MultipartPart {
                name: "file",
                filename: Some("a.json"),
                content_type: Some(bad),
                content: MultipartContent::Bytes(b"a"),
            }];
            assert_token_rejected(
                send_multipart(
                    port,
                    &secret,
                    "/ok",
                    &mut parts,
                    Duration::from_secs(1),
                    None,
                ),
                "part.content_type",
            );
        }
        for bad in ["a.json\r", "a.json\n", "a.json\0"] {
            let mut parts = [MultipartPart {
                name: "file",
                filename: Some(bad),
                content_type: Some("application/json"),
                content: MultipartContent::Bytes(b"a"),
            }];
            let err = send_multipart(
                port,
                &secret,
                "/ok",
                &mut parts,
                Duration::from_secs(1),
                None,
            )
            .err()
            .expect("expected filename validation error");
            assert!(
                err.contains("Nome de arquivo inválido"),
                "expected filename validation error, got: {err}"
            );
            assert!(!err.contains("AUTH_FAILED"));
        }

        match listener.accept() {
            Err(e) if e.kind() == io::ErrorKind::WouldBlock => {}
            other => panic!("validation failure must not open any TCP connection, got: {other:?}"),
        }
    }

    #[test]
    fn valid_server_receives_request_on_same_keepalive_connection() {
        let secret_bytes = [0x42u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            answer_valid_handshake(&mut reader, &secret_bytes);

            let (second_line, second_body) = read_single_http_request(&mut reader).unwrap();
            assert!(second_line.starts_with("PUT /api/v1/analytics/library/m1 HTTP/1.1"));
            assert_eq!(second_body, b"{\"homeTeam\":\"A\"}");
            let resp_body = r#"{"id":"m1"}"#;
            let resp = format!(
                "HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                resp_body.len(),
                resp_body
            );
            reader.get_mut().write_all(resp.as_bytes()).unwrap();
        });

        let response = send_request(
            port,
            &secret,
            "PUT",
            "/api/v1/analytics/library/m1",
            Some("application/json"),
            br#"{"homeTeam":"A"}"#,
            Duration::from_secs(5),
        )
        .unwrap();
        assert_eq!(response.status, 200);
        assert_eq!(response.body, br#"{"id":"m1"}"#);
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
            answer_valid_handshake(&mut reader, &secret_bytes);

            let (line, body) = read_single_http_request(&mut reader).unwrap();
            assert!(line.starts_with("POST /api/v1/analytics/library HTTP/1.1"));
            let text = String::from_utf8(body).unwrap();
            let boundary = text.lines().next().unwrap().strip_prefix("--").unwrap();
            assert!(text.ends_with(&format!("--{boundary}--\r\n")));
            assert!(text.contains("name=\"file\"; filename=\"match.json\""));
            assert!(text.contains("{\"frames\":[]}"));
            assert!(text.contains("name=\"metadata\""));
            assert!(text.contains("{\"homeTeam\":\"A\"}"));
            reader
                .get_mut()
                .set_read_timeout(Some(Duration::from_millis(100)))
                .unwrap();
            let mut leftover = [0u8; 1];
            assert!(
                reader.read(&mut leftover).is_err(),
                "no leftover bytes expected"
            );

            let resp_body = r#"{"created":true}"#;
            let resp = format!(
                "HTTP/1.1 201 Created\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",
                resp_body.len(),
                resp_body
            );
            reader.get_mut().write_all(resp.as_bytes()).unwrap();
        });

        let mut file_bytes = b"{\"frames\":[]}".as_slice();
        let mut parts = [
            MultipartPart {
                name: "file",
                filename: Some("match.json"),
                content_type: Some("application/json"),
                content: MultipartContent::Stream {
                    reader: &mut file_bytes,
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
            let body = format!("{{\"hmac\":\"{fake_hmac}\"}}");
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

        let mut payload = b"SENSITIVE_MATCH_JSON_PAYLOAD".as_slice();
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
    fn listener_closing_mid_handshake_receives_zero_body_bytes() {
        let secret = Secret::from_bytes([0x22u8; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let leaked_bytes = Arc::new(AtomicUsize::new(usize::MAX));
        let leaked_clone = Arc::clone(&leaked_bytes);

        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            stream
                .set_read_timeout(Some(Duration::from_millis(500)))
                .unwrap();
            let mut reader = BufReader::new(stream);
            let _ = read_single_http_request(&mut reader).unwrap();
            let _ = reader
                .get_mut()
                .write_all(b"HTTP/1.1 200 OK\r\nContent-Length: 80\r\n\r\n{\"hmac\":\"");
            let _ = reader.get_mut().flush();
            let _ = reader.get_mut().shutdown(std::net::Shutdown::Write);
            let mut extra = Vec::new();
            let _ = reader.read_to_end(&mut extra);
            leaked_clone.store(extra.len(), Ordering::SeqCst);
        });

        let err = send_request(
            port,
            &secret,
            "POST",
            "/api/v1/analytics/library/m1/open",
            Some("application/json"),
            b"SENSITIVE_DATA",
            Duration::from_secs(5),
        )
        .err()
        .expect("mid-handshake close must fail");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        server.join().unwrap();
        assert_eq!(leaked_bytes.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn listener_replaying_stale_nonce_is_rejected_with_zero_body_bytes() {
        let secret_bytes = [0x33u8; 32];
        let secret = Secret::from_bytes(secret_bytes);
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
            let stale_nonce = "a".repeat(64);
            let mut msg = Vec::new();
            msg.extend_from_slice(HANDSHAKE_PREFIX);
            msg.extend_from_slice(stale_nonce.as_bytes());
            let stale_proof = encode_hex(&hmac_sha256(&secret_bytes, &msg));
            let body = format!("{{\"hmac\":\"{stale_proof}\"}}");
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

        let err = send_request(
            port,
            &secret,
            "PUT",
            "/api/v1/analytics/library/m1",
            Some("application/json"),
            b"SENSITIVE_METADATA",
            Duration::from_secs(5),
        )
        .err()
        .expect("stale nonce replay must be rejected");
        assert!(err.contains("AUTH_FAILED:"), "unexpected error: {err}");
        server.join().unwrap();
        assert_eq!(leaked_bytes.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn rejects_redirect_and_strict_http_parser_edge_cases() {
        let secret = Secret::from_bytes([0x11; 32]);
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            let _ = read_single_http_request(&mut reader).unwrap();
            let _ = reader.get_mut().write_all(
                b"HTTP/1.1 302 Found\r\nLocation: http://example.com\r\nContent-Length: 0\r\n\r\n",
            );
        });
        let err = send_request(
            port,
            &secret,
            "GET",
            "/ok",
            None,
            &[],
            Duration::from_secs(5),
        )
        .err()
        .unwrap();
        assert!(err.contains("AUTH_FAILED:"));
        server.join().unwrap();

        // Headers > 16 KiB rejected
        let huge = format!(
            "HTTP/1.1 200 OK\r\nX-Big: {}\r\n\r\n",
            "a".repeat(MAX_HEADER_BYTES + 10)
        );
        assert!(read_http_response(&mut Cursor::new(huge.as_bytes()), 1024).is_err());

        // Chunked response parsed
        let chunked =
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n5\r\nhello\r\n0\r\n\r\n";
        let (status, _, body) = read_http_response(&mut Cursor::new(&chunked[..]), 1024).unwrap();
        assert_eq!(status, 200);
        assert_eq!(body, b"hello");

        // Transfer-Encoding + Content-Length rejected
        let both = b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nContent-Length: 5\r\n\r\n5\r\nhello\r\n0\r\n\r\n";
        assert!(read_http_response(&mut Cursor::new(&both[..]), 1024).is_err());

        // Duplicate Content-Length rejected
        let dup = b"HTTP/1.1 200 OK\r\nContent-Length: 5\r\nContent-Length: 6\r\n\r\nhello";
        assert!(read_http_response(&mut Cursor::new(&dup[..]), 1024).is_err());

        // 1xx informational response rejected
        let info = b"HTTP/1.1 100 Continue\r\n\r\n";
        assert!(read_http_response(&mut Cursor::new(&info[..]), 1024).is_err());
    }

    #[test]
    fn rejects_post_handshake_redirects_and_response_phase_slow_drip() {
        let secret_bytes = [0x77; 32];
        let secret = Secret::from_bytes(secret_bytes);

        // 302 after handshake in send_request
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            answer_valid_handshake(&mut reader, &secret_bytes);
            let _ = read_single_http_request(&mut reader).unwrap();
            let _ = reader.get_mut().write_all(
                b"HTTP/1.1 302 Found\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n",
            );
        });
        let err = send_request(
            port,
            &secret,
            "GET",
            "/ok",
            None,
            &[],
            Duration::from_secs(5),
        )
        .err()
        .unwrap();
        assert!(err.contains("Redirecionamento"), "unexpected error: {err}");
        server.join().unwrap();

        // 302 after handshake in send_multipart
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            answer_valid_handshake(&mut reader, &secret_bytes);
            let _ = read_single_http_request(&mut reader).unwrap();
            let _ = reader
                .get_mut()
                .write_all(b"HTTP/1.1 307 Temporary Redirect\r\nLocation: http://127.0.0.1/\r\nContent-Length: 0\r\n\r\n");
        });
        let mut parts = [MultipartPart {
            name: "metadata",
            filename: None,
            content_type: Some("application/json"),
            content: MultipartContent::Bytes(b"{}"),
        }];
        let err = send_multipart(
            port,
            &secret,
            "/ok",
            &mut parts,
            Duration::from_secs(5),
            None,
        )
        .err()
        .unwrap();
        assert!(err.contains("Redirecionamento"), "unexpected error: {err}");
        server.join().unwrap();

        // Response-phase slow drip hits overall deadline
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let server = thread::spawn(move || {
            let (stream, _) = listener.accept().unwrap();
            let mut reader = BufReader::new(stream);
            answer_valid_handshake(&mut reader, &secret_bytes);
            let _ = read_single_http_request(&mut reader).unwrap();
            for b in b"HTTP/1.1 200 OK\r\nContent-Length: 100\r\n\r\n" {
                if reader.get_mut().write_all(&[*b]).is_err() {
                    break;
                }
                let _ = reader.get_mut().flush();
                thread::sleep(Duration::from_millis(60));
            }
        });
        let start = Instant::now();
        let err = send_request(
            port,
            &secret,
            "GET",
            "/ok",
            None,
            &[],
            Duration::from_millis(300),
        )
        .err()
        .expect("response slow drip must time out");
        assert!(start.elapsed() < Duration::from_secs(2), "err={err}");
        server.join().unwrap();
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
