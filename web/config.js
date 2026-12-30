// Runtime API base resolver (zero hardcoded secrets)
window.CREWIS_CONFIG = (function () {
  var host = window.location.hostname || "";
  var isLocal = host === "127.0.0.1" || host === "localhost" || host === "";
  return {
    env: isLocal ? "local" : "production",
    apiBase: isLocal ? "http://127.0.0.1:8001" : "https://crewis-api.onrender.com",
    portalUrl: "https://kaashverse-portal.pages.dev/"
  };
})();
