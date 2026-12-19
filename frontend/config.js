// Frontend runtime configuration for split-origin deployments (Cloudflare Workers Assets -> Render).
// Preserves any pre-set window.FORMFLOW_CONFIG override (e.g., for local two-port verification).
// Defaults to same-origin on localhost / 127.0.0.1 and to live Render/Cloudflare origins in production.
(function () {
    var PROD_API_ORIGIN = "https://formflow-api-84vh.onrender.com";
    var PROD_FRONTEND_ORIGIN = "https://form-flow.gssriram.workers.dev";
    var host = (typeof window !== "undefined" && window.location && window.location.hostname) || "";
    var isLocal = host === "localhost" || host === "127.0.0.1" || host === "::1";
    var existing = (typeof window !== "undefined" && window.FORMFLOW_CONFIG) || {};
    var defaultApi = isLocal ? "" : PROD_API_ORIGIN;
    var defaultFrontend = isLocal
        ? ((typeof window !== "undefined" && window.location && window.location.origin) || "http://127.0.0.1:8000")
        : PROD_FRONTEND_ORIGIN;

    if (typeof window !== "undefined") {
        window.FORMFLOW_CONFIG = {
            API_ORIGIN: typeof existing.API_ORIGIN === "string" ? existing.API_ORIGIN : defaultApi,
            FRONTEND_ORIGIN: typeof existing.FRONTEND_ORIGIN === "string" && existing.FRONTEND_ORIGIN.trim()
                ? existing.FRONTEND_ORIGIN
                : defaultFrontend
        };
    }
})();
