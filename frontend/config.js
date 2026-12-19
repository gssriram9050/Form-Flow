// Frontend runtime configuration for split-origin deployments (Cloudflare Pages -> Render).
// Keep API_ORIGIN empty ("") when served from the same origin locally via uvicorn.
// Before deploying to Cloudflare Pages, set API_ORIGIN to your Render backend URL, e.g.:
// window.FORMFLOW_CONFIG = { API_ORIGIN: "https://your-formflow-api.onrender.com" };
window.FORMFLOW_CONFIG = window.FORMFLOW_CONFIG || {
    API_ORIGIN: ""
};
