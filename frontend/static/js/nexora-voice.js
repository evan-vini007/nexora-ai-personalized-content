/* =========================================================
   NEXORA — VOICE INPUT
   ---------------------------------------------------------
   Speak a question into the question box with the browser's own
   speech recognition (Web Speech API). Nothing is sent to NEXORA's
   server until the reader presses Generate, exactly as with typing.

   On-device first: where the browser can recognise the chosen
   language on this computer (SpeechRecognition.available /
   processLocally), it does, after a one-time download of the browser's
   speech model if needed. Otherwise the browser's own online speech
   service is the only option; the reader is told that their audio goes
   to that service and asked once before it is used. Browsers without
   speech recognition (e.g. Firefox) say so, and typing works as always.

   The text goes into the textarea through the same "input" event as
   typing, so resizing and validation are shared. Speech is never
   submitted automatically.
   ========================================================= */

const NexoraVoice = (() => {

    const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;

    const LANG_KEY = "nexora.voiceLang";
    const CLOUD_KEY = "nexora.voiceCloudOk";

    // Offered in the picker; the browser's own language is added if missing.
    const LANGUAGES = [
        ["en-US", "English (US)"], ["en-GB", "English (UK)"], ["en-IN", "English (India)"],
        ["hi-IN", "Hindi"], ["ta-IN", "Tamil"], ["te-IN", "Telugu"], ["ml-IN", "Malayalam"],
        ["kn-IN", "Kannada"], ["bn-IN", "Bengali"], ["mr-IN", "Marathi"],
        ["es-ES", "Spanish"], ["fr-FR", "French"], ["de-DE", "German"], ["pt-BR", "Portuguese (Brazil)"],
        ["it-IT", "Italian"], ["ja-JP", "Japanese"], ["ko-KR", "Korean"], ["zh-CN", "Chinese (Simplified)"],
        ["ar-SA", "Arabic"], ["ru-RU", "Russian"]
    ];

    const ERRORS = {
        "not-allowed": "Microphone access is blocked. Allow the microphone for this site in the browser's settings, then try again.",
        "service-not-allowed": "The browser did not allow speech recognition here. You can type your question instead.",
        "audio-capture": "No microphone was found. Check that one is connected, or type your question.",
        "no-speech": "No speech was heard. Press the microphone and try again.",
        "network": "The browser's speech service could not be reached. Check the connection, or type your question.",
        "language-not-supported": "This language is not supported for voice input here. Choose another one below the box.",
        "bad-grammar": "Speech recognition failed. Please try again."
    };

    const $ = id => document.getElementById(id);

    const voice = {
        recognition: null,
        listening: false,
        starting: false,
        base: "",              // text in the box before this recording
        heard: "",             // final text recognised so far
        writing: false,        // our own updates to the box
        handedOver: false,     // the reader typed: the box is theirs again
        local: false
    };

    /* ================= SMALL HELPERS ================= */

    function storage(key, value) {
        try {
            if (value === undefined) return localStorage.getItem(key);
            if (value === null) localStorage.removeItem(key);
            else localStorage.setItem(key, value);
        }
        catch (error) {
            // private mode: remember nothing
        }
        return null;
    }

    function language() {
        return $("voiceLang").value || navigator.language || "en-US";
    }

    function status(text, kind = "") {
        const el = $("voiceStatus");
        el.textContent = text;
        el.className = "voice-status" + (kind ? ` is-${kind}` : "");
        el.hidden = !text;
    }

    function setListening(on) {
        voice.listening = on;
        const button = $("micBtn");
        button.classList.toggle("is-listening", on);
        button.setAttribute("aria-pressed", String(on));
        button.setAttribute("aria-label", on ? "Stop voice input" : "Speak your question");
        button.title = on ? "Stop voice input" : "Speak your question";
    }

    // The recognised text, written the way typing would write it.
    function write(interim = "") {
        const box = $("topic");
        // (no trailing space: typing after dictation starts cleanly)
        const spoken = (voice.heard + interim).replace(/\s+/g, " ").trim();
        const joiner = voice.base && spoken && !/\s$/.test(voice.base) ? " " : "";
        voice.writing = true;
        box.value = voice.base + joiner + spoken;
        box.dispatchEvent(new Event("input", { bubbles: true }));
        voice.writing = false;
        box.scrollTop = box.scrollHeight;
    }

    /* ================= ON-DEVICE OR CLOUD ================= */

    // "local", "cloud" or "cancel"
    async function chooseMode(lang) {

        if (typeof Recognition.available === "function") {
            let state = "unavailable";
            try {
                state = await Recognition.available({ langs: [lang], processLocally: true });
            }
            catch (error) {
                state = "unavailable";
            }

            if (state === "available") {
                return "local";
            }

            if ((state === "downloadable" || state === "downloading") && typeof Recognition.install === "function") {
                status("Downloading the browser's on-device speech model for this language (one time only)…", "busy");
                try {
                    if (await Recognition.install({ langs: [lang], processLocally: true })) {
                        return "local";
                    }
                }
                catch (error) {
                    // fall through to the online service
                }
            }
        }

        return (storage(CLOUD_KEY) === "1") ? "cloud" : askCloud();

    }

    // Asks once whether the browser's online service may be used.
    function askCloud() {
        return new Promise(resolve => {
            const panel = $("voiceConsent");
            status("");
            panel.hidden = false;
            $("voiceConsentOk").focus();

            const done = choice => {
                panel.hidden = true;
                $("voiceConsentOk").removeEventListener("click", ok);
                $("voiceConsentCancel").removeEventListener("click", cancel);
                resolve(choice);
            };
            const ok = () => {
                if ($("voiceConsentRemember").checked) storage(CLOUD_KEY, "1");
                done("cloud");
            };
            const cancel = () => {
                status("Voice input is off. You can type your question.");
                done("cancel");
            };

            $("voiceConsentOk").addEventListener("click", ok);
            $("voiceConsentCancel").addEventListener("click", cancel);
        });
    }

    /* ================= RECORDING ================= */

    async function start() {

        if (!Recognition) {
            status("Voice input is not supported in this browser (it works in recent Chrome, Edge and Safari). " +
                   "You can type your question.", "error");
            return;
        }

        if (voice.listening || voice.starting) {
            return;
        }

        voice.starting = true;
        $("micBtn").disabled = true;
        const lang = language();

        let mode;
        try {
            mode = await chooseMode(lang);
        }
        finally {
            voice.starting = false;
            $("micBtn").disabled = false;
        }

        if (mode === "cancel") {
            $("micBtn").focus();
            return;
        }

        const recognition = new Recognition();
        recognition.lang = lang;
        recognition.continuous = true;          // a whole question, pauses included
        recognition.interimResults = true;      // words appear while speaking
        recognition.maxAlternatives = 1;
        voice.local = mode === "local";
        if ("processLocally" in recognition) {
            recognition.processLocally = voice.local;
        }

        const box = $("topic");
        voice.base = box.value;
        voice.heard = "";
        voice.recognition = recognition;

        recognition.onstart = () => {
            setListening(true);
            status(voice.local
                ? "Listening (on this device)… Speak your question, then press the microphone to stop."
                : "Listening… Speak your question, then press the microphone to stop.", "live");
        };

        recognition.onresult = event => {
            if (recognition !== voice.recognition || voice.handedOver) return;
            let interim = "";
            for (let i = event.resultIndex; i < event.results.length; i++) {
                const text = event.results[i][0].transcript;
                if (event.results[i].isFinal) {
                    voice.heard += text.endsWith(" ") ? text : `${text} `;
                }
                else {
                    interim += text;
                }
            }
            write(interim);
        };

        recognition.onerror = event => {
            if (recognition !== voice.recognition) return;
            if (event.error === "aborted") return;
            status(ERRORS[event.error] || `Speech recognition stopped (${event.error}). Please try again.`,
                   event.error === "no-speech" ? "" : "error");
            voice.failed = true;
        };

        recognition.onend = () => {
            if (recognition !== voice.recognition) return;
            voice.recognition = null;
            setListening(false);
            if (voice.handedOver) {
                // the reader typed meanwhile: their text is left as it is
                voice.handedOver = false;
                status("Voice input stopped because you started typing.");
                return;
            }
            // keep only what was recognised for certain
            write("");
            const box = $("topic");
            box.value = box.value.replace(/\s+$/, "");
            box.dispatchEvent(new Event("input", { bubbles: true }));
            if (!voice.failed) {
                status(voice.heard.trim()
                    ? "Done. Check or edit the text, then press Generate."
                    : "No speech was recognised. Press the microphone to try again.");
            }
            voice.failed = false;
        };

        voice.failed = false;
        voice.handedOver = false;
        try {
            recognition.start();
        }
        catch (error) {
            voice.recognition = null;
            status("Voice input could not start. Please try again.", "error");
        }

    }

    // Stops listening; what was recognised stays in the box.
    function stop() {
        if (voice.recognition) {
            voice.recognition.stop();
        }
    }

    function toggle() {
        if (voice.listening) stop();
        else start();
    }

    /* ================= SET-UP ================= */

    function fillLanguages() {
        const select = $("voiceLang");
        const own = navigator.language || "en-US";
        const options = LANGUAGES.slice();
        if (!options.some(([code]) => code.toLowerCase() === own.toLowerCase())) {
            options.unshift([own, `${own} (browser)`]);
        }
        select.innerHTML = options.map(([code, name]) => `<option value="${code}">${name}</option>`).join("");
        const saved = storage(LANG_KEY);
        const pick = [saved, own].find(code => code && options.some(([c]) => c === code))
            || options.find(([c]) => c.split("-")[0] === own.split("-")[0])?.[0] || "en-US";
        select.value = pick;
        select.addEventListener("change", () => storage(LANG_KEY, select.value));
    }

    function bind() {

        fillLanguages();
        $("voiceLangWrap").hidden = !Recognition;

        $("micBtn").addEventListener("click", toggle);

        // Typing while listening: the reader takes over, the text stays.
        $("topic").addEventListener("input", () => {
            if (voice.listening && !voice.writing) {
                voice.handedOver = true;
                stop();
            }
        });

        document.addEventListener("keydown", event => {
            if (event.key === "Escape" && voice.listening) {
                stop();
            }
        });

    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", bind);
    }
    else {
        bind();
    }

    return { start, stop, supported: Boolean(Recognition) };

})();
