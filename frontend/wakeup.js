(function (window, document) {
    "use strict";

    if (window.FormFlowWakeup) {
        return;
    }

    var HEALTH_PATH = "/api/v1/health";
    var RECENT_AWAKE_MS = 45000;
    var SLOW_PILL_DELAY_MS = 800;
    var CONNECTED_HIDE_DELAY_MS = 1400;
    var DEFAULT_MAX_WAIT_MS = 85000;

    var nativeFetch = typeof window.fetch === "function" ? window.fetch.bind(window) : null;

    var lastAwakeAt = 0;
    var wakePromise = null;
    var currentMessage = "Waking up server...";
    var slowTimer = null;
    var hideTimer = null;
    var elapsedTimer = null;
    var wakeStartedAt = 0;
    var pillVisible = false;
    var pillState = "hidden"; // hidden | waking | connected | error

    var busyTokens = new Set();

    function getApiOrigin() {
        var cfg = window.FORMFLOW_CONFIG || {};
        return String(cfg.API_ORIGIN || "").trim().replace(/\/+$/, "");
    }

    function resolveUrl(path) {
        var p = String(path || "");
        if (/^https?:\/\//i.test(p)) {
            return p;
        }
        if (p && !p.startsWith("/")) {
            p = "/" + p;
        }
        return getApiOrigin() + p;
    }

    function extractPathname(urlStr) {
        try {
            return new URL(String(urlStr || ""), window.location.origin).pathname || "/";
        } catch (_) {
            return String(urlStr || "").split("?")[0] || "/";
        }
    }

    function isHealthUrl(urlStr) {
        return extractPathname(urlStr) === HEALTH_PATH;
    }

    function isApiUrl(urlStr) {
        var s = String(urlStr || "");
        if (!s) return false;
        var pathname = extractPathname(s);
        if (pathname.startsWith("/api/")) {
            return true;
        }
        var origin = getApiOrigin();
        return Boolean(origin && s.startsWith(origin + "/"));
    }

    function formatClockTime() {
        try {
            return new Date().toISOString().slice(11, 19) + " UTC";
        } catch (_) {
            return "just now";
        }
    }

    function isAwake() {
        return lastAwakeAt > 0 && (Date.now() - lastAwakeAt) < RECENT_AWAKE_MS;
    }

    // -------------------------------------------------------------------------
    // Active-only beforeunload leave-guard
    // -------------------------------------------------------------------------
    function onBeforeUnload(event) {
        if (busyTokens.size === 0) return undefined;
        event.preventDefault();
        event.returnValue = "";
        return "";
    }

    function syncBeforeUnload() {
        if (busyTokens.size > 0) {
            window.addEventListener("beforeunload", onBeforeUnload);
        } else {
            window.removeEventListener("beforeunload", onBeforeUnload);
        }
    }

    function beginBusy(token) {
        if (!token) return;
        busyTokens.add(String(token));
        syncBeforeUnload();
    }

    function endBusy(token) {
        if (!token) return;
        busyTokens.delete(String(token));
        syncBeforeUnload();
    }

    function isBusy() {
        return busyTokens.size > 0;
    }

    // -------------------------------------------------------------------------
    // Fixed Top Wake-Up Progress Pill
    // -------------------------------------------------------------------------
    var pillRefs = null;
    var pendingPillArgs = null;

    document.addEventListener("DOMContentLoaded", function () {
        if (pendingPillArgs) {
            var args = pendingPillArgs;
            pendingPillArgs = null;
            renderPill(args[0], args[1], args[2]);
        }
    });

    function ensurePillDom() {
        if (pillRefs) return pillRefs;
        if (!document.body) return null;

        var styleId = "ff-wakeup-pill-styles";
        if (!document.getElementById(styleId)) {
            var style = document.createElement("style");
            style.id = styleId;
            style.textContent = [
                "#ff-wakeup-pill {",
                "  position: fixed; top: 14px; left: 50%; transform: translateX(-50%);",
                "  z-index: 99999; display: none; align-items: center; gap: 10px;",
                "  max-width: calc(100vw - 24px); padding: 8px 14px; border-radius: 999px;",
                "  background: rgba(15, 19, 28, 0.96); color: #F8FAFC;",
                "  border: 1px solid rgba(99, 102, 241, 0.42);",
                "  box-shadow: 0 12px 28px rgba(2, 6, 23, 0.55);",
                "  font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;",
                "  font-size: 0.82rem; font-weight: 500; line-height: 1.3; backdrop-filter: blur(10px);",
                "}",
                "#ff-wakeup-pill[data-state='connected'] { border-color: rgba(16, 185, 129, 0.5); }",
                "#ff-wakeup-pill[data-state='error'] { border-color: rgba(239, 68, 68, 0.55); }",
                "#ff-wakeup-dot {",
                "  width: 8px; height: 8px; border-radius: 999px; flex-shrink: 0;",
                "  background: #38BDF8; box-shadow: 0 0 0 3px rgba(56, 189, 248, 0.2);",
                "}",
                "#ff-wakeup-pill[data-state='waking'] #ff-wakeup-dot { animation: ffWakePulse 1.1s ease-in-out infinite; }",
                "#ff-wakeup-pill[data-state='connected'] #ff-wakeup-dot { background: #10B981; box-shadow: 0 0 0 3px rgba(16, 185, 129, 0.2); }",
                "#ff-wakeup-pill[data-state='error'] #ff-wakeup-dot { background: #EF4444; box-shadow: 0 0 0 3px rgba(239, 68, 68, 0.2); }",
                "#ff-wakeup-text { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 70vw; }",
                "#ff-wakeup-retry {",
                "  display: none; background: rgba(99, 102, 241, 0.2); color: #C7D2FE;",
                "  border: 1px solid rgba(99, 102, 241, 0.45); border-radius: 999px;",
                "  padding: 3px 10px; font-size: 0.76rem; font-weight: 600; cursor: pointer; flex-shrink: 0;",
                "}",
                "#ff-wakeup-retry:hover { background: rgba(99, 102, 241, 0.35); color: #FFFFFF; }",
                "@keyframes ffWakePulse { 0%, 100% { opacity: 1; transform: scale(1); } 50% { opacity: 0.45; transform: scale(0.82); } }"
            ].join("\n");
            document.head.appendChild(style);
        }

        var root = document.getElementById("ff-wakeup-pill");
        if (!root) {
            root = document.createElement("div");
            root.id = "ff-wakeup-pill";
            root.setAttribute("role", "status");
            root.setAttribute("aria-live", "polite");

            var dot = document.createElement("span");
            dot.id = "ff-wakeup-dot";
            var text = document.createElement("span");
            text.id = "ff-wakeup-text";
            var retry = document.createElement("button");
            retry.id = "ff-wakeup-retry";
            retry.type = "button";
            retry.textContent = "Retry";
            retry.addEventListener("click", function () {
                ensureAwake({ silentIfFast: false, force: true, message: currentMessage });
            });

            root.appendChild(dot);
            root.appendChild(text);
            root.appendChild(retry);
            document.body.appendChild(root);
        }

        pillRefs = {
            root: root,
            text: root.querySelector("#ff-wakeup-text"),
            retry: root.querySelector("#ff-wakeup-retry")
        };
        return pillRefs;
    }

    function clearTimers() {
        if (slowTimer) {
            clearTimeout(slowTimer);
            slowTimer = null;
        }
        if (hideTimer) {
            clearTimeout(hideTimer);
            hideTimer = null;
        }
        if (elapsedTimer) {
            clearInterval(elapsedTimer);
            elapsedTimer = null;
        }
    }

    function renderPill(state, message, showRetry) {
        pillState = state;
        if (state === "hidden") {
            pendingPillArgs = null;
            pillVisible = false;
            if (pillRefs && pillRefs.root) {
                pillRefs.root.style.display = "none";
                pillRefs.root.setAttribute("data-state", "hidden");
            }
            return;
        }

        var refs = ensurePillDom();
        if (!refs) {
            pillVisible = true;
            pendingPillArgs = [state, message, showRetry];
            return;
        }
        pendingPillArgs = null;
        pillVisible = true;
        refs.root.style.display = "inline-flex";
        refs.root.setAttribute("data-state", state);
        if (refs.text) refs.text.textContent = message;
        if (refs.retry) refs.retry.style.display = showRetry ? "inline-flex" : "none";
    }

    function updateWakingText() {
        if (pillState !== "waking" || !pillVisible) return;
        var secs = Math.max(1, Math.floor((Date.now() - wakeStartedAt) / 1000));
        var showRetry = secs >= 8;
        renderPill("waking", currentMessage + " " + secs + "s", showRetry);
    }

    function startWakingUi(silentIfFast) {
        if (hideTimer) {
            clearTimeout(hideTimer);
            hideTimer = null;
        }
        if (!wakeStartedAt) wakeStartedAt = Date.now();

        if (elapsedTimer) clearInterval(elapsedTimer);
        elapsedTimer = setInterval(updateWakingText, 1000);

        if (!silentIfFast) {
            if (slowTimer) {
                clearTimeout(slowTimer);
                slowTimer = null;
            }
            var secs = Math.max(0, Math.floor((Date.now() - wakeStartedAt) / 1000));
            renderPill("waking", secs > 0 ? (currentMessage + " " + secs + "s") : currentMessage, secs >= 8);
        } else if (!pillVisible && !slowTimer) {
            slowTimer = setTimeout(function () {
                slowTimer = null;
                if (wakePromise) {
                    var secs = Math.max(1, Math.floor((Date.now() - wakeStartedAt) / 1000));
                    renderPill("waking", currentMessage + " " + secs + "s", secs >= 8);
                }
            }, SLOW_PILL_DELAY_MS);
        }
    }

    function finishWakingConnected() {
        var wasVisible = pillVisible;
        clearTimers();
        wakeStartedAt = 0;
        if (!wasVisible) {
            renderPill("hidden", "", false);
            return;
        }
        renderPill("connected", "Connected", false);
        hideTimer = setTimeout(function () {
            hideTimer = null;
            renderPill("hidden", "", false);
        }, CONNECTED_HIDE_DELAY_MS);
    }

    function finishWakingError(errMsg) {
        clearTimers();
        wakeStartedAt = 0;
        renderPill("error", errMsg, true);
    }

    // -------------------------------------------------------------------------
    // Health Polling
    // -------------------------------------------------------------------------
    async function probeHealthOnce() {
        if (!nativeFetch) return { ok: true, transient: false };
        var url = resolveUrl(HEALTH_PATH);
        try {
            var res = await nativeFetch(url, { cache: "no-store", credentials: "omit" });
            var rawText = await res.text().catch(function () { return ""; });
            var ct = res.headers && res.headers.get ? String(res.headers.get("content-type") || "").toLowerCase() : "";
            var looksHtml = ct.includes("text/html") || /^<(?:!doctype|html)\b/i.test(rawText.trim());

            if (res.ok && !looksHtml) {
                try {
                    var data = JSON.parse(rawText);
                    if (data && data.status === "healthy") {
                        return { ok: true, status: res.status };
                    }
                } catch (_) {}
                return {
                    ok: false,
                    transient: false,
                    status: res.status,
                    message: "Unexpected health response (HTTP " + res.status + " at " + HEALTH_PATH + ", " + formatClockTime() + ")."
                };
            }

            if (res.status === 502 || res.status === 503 || res.status === 504) {
                return { ok: false, transient: true, status: res.status };
            }

            if (looksHtml && res.status === 404) {
                return {
                    ok: false,
                    transient: false,
                    status: 404,
                    message: "API health route not found (HTML 404 at " + HEALTH_PATH + ", " + formatClockTime() + ")."
                };
            }

            return {
                ok: false,
                transient: false,
                status: res.status,
                message: "Server error (HTTP " + res.status + " at " + HEALTH_PATH + ", " + formatClockTime() + ")."
            };
        } catch (err) {
            if (typeof navigator !== "undefined" && navigator.onLine === false) {
                return {
                    ok: false,
                    transient: false,
                    message: "You appear to be offline (" + HEALTH_PATH + ", " + formatClockTime() + ")."
                };
            }
            return { ok: false, transient: true, networkError: true, error: err };
        }
    }

    function ensureAwake(options) {
        var opts = options || {};
        var silentIfFast = opts.silentIfFast !== false;
        var force = Boolean(opts.force);
        var maxWaitMs = Number(opts.maxWaitMs) > 0 ? Number(opts.maxWaitMs) : DEFAULT_MAX_WAIT_MS;
        if (opts.message) {
            currentMessage = String(opts.message);
        }

        if (!force && isAwake()) {
            return Promise.resolve(true);
        }

        if (wakePromise) {
            if (!silentIfFast) {
                startWakingUi(false);
            }
            return wakePromise;
        }

        wakeStartedAt = Date.now();
        startWakingUi(silentIfFast);

        wakePromise = (async function () {
            var deadline = Date.now() + maxWaitMs;
            var backoffSteps = [1500, 2500, 4000];
            var attempt = 0;

            while (Date.now() <= deadline) {
                var probe = await probeHealthOnce();
                if (probe.ok) {
                    lastAwakeAt = Date.now();
                    finishWakingConnected();
                    return true;
                }

                if (!probe.transient) {
                    lastAwakeAt = 0;
                    finishWakingError(probe.message || ("Server check failed at " + HEALTH_PATH + "."));
                    return false;
                }

                // Transient 502/503/504 or network failure: surface pill immediately
                startWakingUi(false);
                var delayMs = backoffSteps[Math.min(attempt, backoffSteps.length - 1)];
                attempt += 1;
                if (Date.now() + delayMs > deadline) {
                    break;
                }
                await new Promise(function (resolve) { setTimeout(resolve, delayMs); });
            }

            finishWakingError("Server took longer than expected to wake (" + formatClockTime() + "). Click Retry.");
            return false;
        })().finally(function () {
            wakePromise = null;
            currentMessage = "Waking up server...";
        });

        return wakePromise;
    }

    // -------------------------------------------------------------------------
    // Safe Fetch Queue & Retry Wrapper
    // -------------------------------------------------------------------------
    function wrapFetch() {
        if (!nativeFetch || window.fetch._ffWakeWrapped) return;

        var wrapped = async function (input, init) {
            var urlStr = typeof input === "string" ? input : (input && input.url) || "";
            if (!isApiUrl(urlStr) || isHealthUrl(urlStr)) {
                return nativeFetch(input, init);
            }

            var method = ((init && init.method) || (input && input.method) || "GET").toUpperCase();
            var isRead = method === "GET" || method === "HEAD" || method === "OPTIONS";
            var isTelemetry = /\/api\/v1\/public\/forms\/[^/]+\/start$/.test(extractPathname(urlStr));

            // Gate writes (and cold reads) behind /health 200 BEFORE dispatching once
            if (!isAwake() || wakePromise) {
                await ensureAwake({ silentIfFast: isRead });
            }

            var writeToken = (!isRead && !isTelemetry)
                ? ("write:" + Date.now() + ":" + Math.random().toString(36).slice(2, 7))
                : null;
            if (writeToken) beginBusy(writeToken);

            try {
                var res;
                try {
                    res = await nativeFetch(input, init);
                } catch (netErr) {
                    lastAwakeAt = 0;
                    if (!isRead) {
                        // Never blind-re-POST non-idempotent writes after network timeout/error
                        throw netErr;
                    }
                    var wokeRead = await ensureAwake({ silentIfFast: false, force: true });
                    if (!wokeRead) throw netErr;
                    return await nativeFetch(input, init);
                }

                if (res && (res.status === 502 || res.status === 503 || res.status === 504)) {
                    lastAwakeAt = 0;
                    if (!isRead) {
                        // Never re-POST writes blindly on 502/503/504
                        return res;
                    }
                    var wokeAfter5xx = await ensureAwake({ silentIfFast: false, force: true });
                    if (!wokeAfter5xx) return res;
                    return await nativeFetch(input, init);
                }

                if (res && res.status < 500) {
                    lastAwakeAt = Date.now();
                }
                return res;
            } finally {
                if (writeToken) endBusy(writeToken);
            }
        };

        wrapped._ffWakeWrapped = true;
        window.fetch = wrapped;
    }

    // -------------------------------------------------------------------------
    // Versioned localStorage Respondent Draft Helpers
    // -------------------------------------------------------------------------
    function getDraftKey(slug, versionNumber) {
        if (!slug) return null;
        var ver = (versionNumber !== undefined && versionNumber !== null && versionNumber !== "")
            ? String(versionNumber)
            : "1";
        return "ff_draft_v1:" + String(slug) + ":" + ver;
    }

    function saveDraft(slug, versionNumber, answers) {
        var key = getDraftKey(slug, versionNumber);
        if (!key) return false;
        try {
            var payload = {
                version: 1,
                slug: String(slug),
                form_version: versionNumber !== undefined && versionNumber !== null ? versionNumber : 1,
                saved_at: new Date().toISOString(),
                answers: answers || {}
            };
            window.localStorage.setItem(key, JSON.stringify(payload));
            return true;
        } catch (_) {
            return false;
        }
    }

    function loadDraft(slug, versionNumber) {
        var key = getDraftKey(slug, versionNumber);
        if (!key) return null;
        try {
            var raw = window.localStorage.getItem(key);
            if (!raw) return null;
            var parsed = JSON.parse(raw);
            if (!parsed || typeof parsed !== "object" || typeof parsed.answers !== "object") {
                return null;
            }
            return parsed;
        } catch (_) {
            return null;
        }
    }

    function clearDraft(slug, versionNumber) {
        var key = getDraftKey(slug, versionNumber);
        if (!key) return;
        try {
            window.localStorage.removeItem(key);
        } catch (_) {}
    }

    // -------------------------------------------------------------------------
    // Google Sign-In Pre-Wake Intercept & Automatic Startup Pre-Warm
    // -------------------------------------------------------------------------
    var googleAuthPending = false;

    function installGoogleAuthIntercept() {
        document.addEventListener("click", function (event) {
            var btn = event.target && event.target.closest ? event.target.closest("#btn-google-signin") : null;
            if (!btn) return;
            var targetUrl = resolveUrl("/api/auth/google");
            btn.href = targetUrl;

            if (isAwake()) {
                return; // Proceed immediately when server responded recently
            }

            event.preventDefault();
            if (googleAuthPending) return;
            googleAuthPending = true;
            btn.setAttribute("aria-busy", "true");
            var originalText = btn.textContent;

            ensureAwake({
                silentIfFast: false,
                message: "Waking up server for Google Sign-In..."
            }).then(function (ok) {
                googleAuthPending = false;
                btn.removeAttribute("aria-busy");
                if (ok) {
                    window.location.assign(targetUrl);
                } else if (originalText && btn.textContent !== originalText) {
                    btn.textContent = originalText;
                }
            }).catch(function () {
                googleAuthPending = false;
                btn.removeAttribute("aria-busy");
            });
        });
    }

    wrapFetch();
    installGoogleAuthIntercept();

    // Start one silent health pre-warm immediately when script loads
    ensureAwake({ silentIfFast: true });

    window.FormFlowWakeup = {
        ensureAwake: ensureAwake,
        isAwake: isAwake,
        beginBusy: beginBusy,
        endBusy: endBusy,
        isBusy: isBusy,
        getDraftKey: getDraftKey,
        saveDraft: saveDraft,
        loadDraft: loadDraft,
        clearDraft: clearDraft,
        resolveApiUrl: resolveUrl
    };
})(window, document);
