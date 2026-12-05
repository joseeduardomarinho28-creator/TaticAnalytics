package com.taticanalytics.frontend.client;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.URLEncoder;
import java.net.UnknownHostException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.channels.UnresolvedAddressException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.UUID;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JavaType;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.MapperFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.cfg.CoercionAction;
import com.fasterxml.jackson.databind.cfg.CoercionInputShape;
import com.fasterxml.jackson.databind.json.JsonMapper;
import com.fasterxml.jackson.databind.type.LogicalType;
import com.taticanalytics.frontend.model.HeatmapGrid;
import com.taticanalytics.frontend.model.PlayerStats;
import com.taticanalytics.frontend.model.TrackedEntitySummary;

public class AnalyticsApiClient {
    static final String API_PREFIX = "/api/v1/analytics";

    private final AnalyticsApiConfig config;
    private final HttpClient httpClient;
    private final ObjectMapper objectMapper;
    private final JavaType entityListType;
    private final JavaType possessionMapType;

    public AnalyticsApiClient() {
        this(AnalyticsApiConfig.load());
    }

    public AnalyticsApiClient(AnalyticsApiConfig config) {
        this(config, createDefaultHttpClient(config), createDefaultObjectMapper());
    }

    public AnalyticsApiClient(AnalyticsApiConfig config, HttpClient httpClient) {
        this(config, httpClient, createDefaultObjectMapper());
    }

    public AnalyticsApiClient(AnalyticsApiConfig config, HttpClient httpClient, ObjectMapper objectMapper) {
        if (config == null) {
            throw new IllegalArgumentException("A configuração da API não pode ser nula.");
        }
        if (httpClient == null) {
            throw new IllegalArgumentException("O HttpClient não pode ser nulo.");
        }
        if (objectMapper == null) {
            throw new IllegalArgumentException("O ObjectMapper não pode ser nulo.");
        }
        this.config = config;
        this.httpClient = httpClient;
        this.objectMapper = objectMapper;
        this.entityListType = objectMapper.getTypeFactory()
                .constructCollectionType(List.class, TrackedEntitySummary.class);
        this.possessionMapType = objectMapper.getTypeFactory()
                .constructMapType(LinkedHashMap.class, Integer.class, Double.class);
    }

    public static ObjectMapper createDefaultObjectMapper() {
        return JsonMapper.builder()
                .configure(DeserializationFeature.FAIL_ON_UNKNOWN_PROPERTIES, false)
                .configure(DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES, true)
                .configure(DeserializationFeature.FAIL_ON_TRAILING_TOKENS, true)
                .configure(DeserializationFeature.ACCEPT_FLOAT_AS_INT, false)
                .configure(MapperFeature.ALLOW_COERCION_OF_SCALARS, false)
                .withCoercionConfig(LogicalType.Textual, config -> config
                        .setCoercion(CoercionInputShape.Integer, CoercionAction.Fail)
                        .setCoercion(CoercionInputShape.Float, CoercionAction.Fail)
                        .setCoercion(CoercionInputShape.Boolean, CoercionAction.Fail))
                .build();
    }

    private static HttpClient createDefaultHttpClient(AnalyticsApiConfig config) {
        if (config == null) {
            throw new IllegalArgumentException("A configuração da API não pode ser nula.");
        }
        return HttpClient.newBuilder()
                .connectTimeout(config.connectTimeout())
                .build();
    }

    public AnalyticsApiConfig getConfig() {
        return config;
    }

    /**
     * Validates and uploads a local tracking JSON file, returning the match ID from HTTP 201.
     * Uses {@link AnalyticsApiConfig#uploadTimeout()} (separate from query timeouts) and never
     * retries automatically. Keep the file stable until this method returns. Call off the UI
     * thread and interrupt the calling thread to request cancellation. Neither a timeout nor
     * cancellation guarantees that the server did not receive or register the match; retrying
     * blindly may register a duplicate and evict an older match from the server store. Progress
     * callbacks may run on another thread and must return promptly; any {@link RuntimeException}
     * or {@link Error} thrown by the callback aborts publication and propagates directly.
     * Publishing all file bytes does not confirm receipt or completion of server processing.
     * Generic transport {@link IOException}s without local file evidence are reported as
     * {@link ApiClientException.ErrorKind#TRANSPORT_ERROR} and are not classified as size errors.
     *
     * @throws UploadValidationException for an invalid local file, one over the 20 MiB default
     *         limit, a file changed before or during publication, or a local file read failure
     * @throws ApiClientException for cancellation, upload timeout, a failed request (including
     *         HTTP 400, 413, 415 or 500), or an invalid server response
     */
    public String uploadMatch(Path file, UploadProgress progress) {
        return uploadMatch(file, progress, Files::newInputStream);
    }

    String uploadMatch(Path file, UploadProgress progress, MatchUploadBody.StreamOpener streamOpener) {
        Objects.requireNonNull(progress, "progress");
        Objects.requireNonNull(streamOpener, "streamOpener");
        URI uri = buildUri("/matches", Map.of());
        String boundary = UUID.randomUUID().toString();
        try (MatchUploadBody upload = MatchUploadBody.prepare(file, boundary, progress, streamOpener)) {
            HttpRequest request = HttpRequest.newBuilder(uri)
                    .timeout(config.uploadTimeout())
                    .header("Accept", "application/json")
                    .header("Content-Type", "multipart/form-data; boundary=" + boundary)
                    .POST(upload.publisher())
                    .build();
            String responseBody = requireSuccess(sendUpload(request, upload), uri, 201, 201);
            JsonNode matchId = deserialize(uri, responseBody, JsonNode.class).path("matchId");
            if (!matchId.isTextual() || matchId.textValue().isBlank()) {
                throw ApiClientException.deserializationError(uri, responseBody, "matchId ausente ou inválido.", null);
            }
            return matchId.textValue();
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw ApiClientException.interrupted(uri, ex);
        } catch (IOException ex) {
            throw translateIoException(uri, ex);
        }
    }

    public List<TrackedEntitySummary> listEntities() {
        URI uri = buildUri("/players", Map.of());
        String body = sendGet(uri);
        List<TrackedEntitySummary> entities = deserialize(uri, body, entityListType);
        for (TrackedEntitySummary entity : entities) {
            if (entity == null) {
                throw ApiClientException.deserializationError(
                        uri,
                        body,
                        "A lista de entidades contém elemento nulo.",
                        null);
            }
        }
        return List.copyOf(entities);
    }

    public PlayerStats getPlayerStats(int playerId) {
        URI uri = buildUri("/player/" + playerId + "/stats", Map.of());
        String body = sendGet(uri);
        return deserialize(uri, body, PlayerStats.class);
    }

    public Map<Integer, Double> getPossessionPerPlayer() {
        return getPossessionPerPlayer(null);
    }

    public Map<Integer, Double> getPossessionPerPlayer(Double radius) {
        return getPossessionMap("/possession/players", radius);
    }

    public Map<Integer, Double> getPossessionPerTeam() {
        return getPossessionPerTeam(null);
    }

    public Map<Integer, Double> getPossessionPerTeam(Double radius) {
        return getPossessionMap("/possession/teams", radius);
    }

    public HeatmapGrid getPlayerHeatmap(int playerId) {
        return getPlayerHeatmap(playerId, null, null, null, null);
    }

    public HeatmapGrid getPlayerHeatmap(
            int playerId,
            Integer rows,
            Integer cols,
            Double fieldWidth,
            Double fieldHeight) {
        Map<String, String> queryParams = new LinkedHashMap<>();
        if (rows != null) {
            queryParams.put("rows", Integer.toString(rows));
        }
        if (cols != null) {
            queryParams.put("cols", Integer.toString(cols));
        }
        if (fieldWidth != null) {
            queryParams.put("fieldWidth", Double.toString(fieldWidth));
        }
        if (fieldHeight != null) {
            queryParams.put("fieldHeight", Double.toString(fieldHeight));
        }

        URI uri = buildUri("/player/" + playerId + "/heatmap", queryParams);
        String body = sendGet(uri);
        return deserialize(uri, body, HeatmapGrid.class);
    }

    private Map<Integer, Double> getPossessionMap(String endpointPath, Double radius) {
        Map<String, String> queryParams = new LinkedHashMap<>();
        if (radius != null) {
            queryParams.put("radius", Double.toString(radius));
        }
        URI uri = buildUri(endpointPath, queryParams);
        String body = sendGet(uri);
        Map<Integer, Double> possession = deserialize(uri, body, possessionMapType);
        for (Map.Entry<Integer, Double> entry : possession.entrySet()) {
            if (entry.getKey() == null || entry.getValue() == null || !Double.isFinite(entry.getValue())) {
                throw ApiClientException.deserializationError(
                        uri,
                        body,
                        "O mapa de posse contém chave ou valor inválido.",
                        null);
            }
        }
        return Collections.unmodifiableMap(possession);
    }

    private URI buildUri(String endpointPath, Map<String, String> queryParams) {
        StringBuilder url = new StringBuilder()
                .append(config.baseUrl())
                .append(API_PREFIX)
                .append(endpointPath);

        if (!queryParams.isEmpty()) {
            url.append('?');
            boolean first = true;
            for (Map.Entry<String, String> entry : queryParams.entrySet()) {
                if (!first) {
                    url.append('&');
                }
                first = false;
                url.append(URLEncoder.encode(entry.getKey(), StandardCharsets.UTF_8))
                        .append('=')
                        .append(URLEncoder.encode(entry.getValue(), StandardCharsets.UTF_8));
            }
        }

        return URI.create(url.toString());
    }

    private String sendGet(URI uri) {
        HttpRequest request = HttpRequest.newBuilder(uri)
                .GET()
                .timeout(config.requestTimeout())
                .header("Accept", "application/json")
                .build();

        return requireSuccess(send(request), uri, 200, 299);
    }

    private HttpResponse<String> send(HttpRequest request) {
        URI uri = request.uri();
        try {
            return httpClient.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        } catch (HttpTimeoutException ex) {
            throw ApiClientException.timeout(uri, ex);
        } catch (IOException ex) {
            throw translateIoException(uri, ex);
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw ApiClientException.interrupted(uri, ex);
        }
    }

    private HttpResponse<String> sendUpload(HttpRequest request, MatchUploadBody upload) {
        URI uri = request.uri();
        try {
            return httpClient.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8));
        } catch (HttpTimeoutException ex) {
            throw ApiClientException.timeout(uri, ex);
        } catch (IOException ex) {
            rethrowLocalFailureIfPresent(upload);
            throw translateIoException(uri, ex);
        } catch (UncheckedIOException ex) {
            rethrowLocalFailureIfPresent(upload);
            throw translateIoException(uri, ex.getCause());
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            throw ApiClientException.interrupted(uri, ex);
        } catch (RuntimeException ex) {
            rethrowLocalFailureIfPresent(upload);
            throw ex;
        }
    }

    private static void rethrowLocalFailureIfPresent(MatchUploadBody upload) {
        Throwable localFailure = upload.localFailure();
        if (localFailure == null) {
            return;
        }
        if (localFailure instanceof RuntimeException runtime) {
            throw runtime;
        }
        if (localFailure instanceof Error error) {
            throw error;
        }
        throw new UploadValidationException(
                UploadValidationException.Kind.INVALID_FILE,
                "Não foi possível ler o arquivo durante o envio.",
                localFailure);
    }

    private String requireSuccess(HttpResponse<String> response, URI uri, int minStatus, int maxStatus) {
        int statusCode = response.statusCode();
        String responseBody = response.body();
        if (statusCode < minStatus || statusCode > maxStatus) {
            ApiErrorResponse apiError = tryParseApiError(responseBody);
            throw ApiClientException.httpError(uri, statusCode, apiError, responseBody);
        }
        return responseBody;
    }

    private ApiClientException translateIoException(URI uri, IOException ex) {
        Throwable current = ex;
        while (current != null) {
            if (current instanceof HttpTimeoutException) {
                return ApiClientException.timeout(uri, ex);
            }
            if (current instanceof ConnectException
                    || current instanceof UnknownHostException
                    || current instanceof UnresolvedAddressException) {
                return ApiClientException.connectionError(uri, ex);
            }
            current = current.getCause();
        }
        return ApiClientException.transportError(uri, ex);
    }

    private ApiErrorResponse tryParseApiError(String responseBody) {
        if (responseBody == null || responseBody.isBlank()) {
            return null;
        }
        try {
            ApiErrorResponse parsed = objectMapper.readValue(responseBody, ApiErrorResponse.class);
            return parsed != null && parsed.hasDetails() ? parsed : null;
        } catch (JsonProcessingException ignored) {
            return null;
        }
    }

    private <T> T deserialize(URI uri, String body, Class<T> targetClass) {
        if (body == null || body.isBlank()) {
            throw ApiClientException.deserializationError(uri, body, "Corpo da resposta vazio.", null);
        }
        try {
            T result = objectMapper.readValue(body, targetClass);
            if (result == null) {
                throw ApiClientException.deserializationError(uri, body, "A resposta JSON foi nula.", null);
            }
            return result;
        } catch (JsonProcessingException ex) {
            throw ApiClientException.deserializationError(uri, body, ex.getOriginalMessage(), ex);
        }
    }

    private <T> T deserialize(URI uri, String body, JavaType targetType) {
        if (body == null || body.isBlank()) {
            throw ApiClientException.deserializationError(uri, body, "Corpo da resposta vazio.", null);
        }
        try {
            T result = objectMapper.readValue(body, targetType);
            if (result == null) {
                throw ApiClientException.deserializationError(uri, body, "A resposta JSON foi nula.", null);
            }
            return result;
        } catch (JsonProcessingException ex) {
            throw ApiClientException.deserializationError(uri, body, ex.getOriginalMessage(), ex);
        }
    }
}
