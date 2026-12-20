/* =========================================================
   NEXORA COURSE ARTWORK
   ---------------------------------------------------------
   An original illustration and a small icon for every course card, drawn
   as inline SVG (no image files to load or go missing, sharp at every
   size, offline). Each picture is a plain sign of the subject - a cup and
   braces, a wireframe, stacked databases - not any product's logo.

   NexoraCourseArt.thumb(course)  the card illustration (decorative)
   NexoraCourseArt.icon(course)   the small badge beside the title
   A course without its own picture gets its category's, then a general
   one, so a new course always has artwork (the "fallback").
   ========================================================= */

const NexoraCourseArt = (() => {

    // [background from, background to, accent] per picture
    const THEMES = {
        java: ["#5b3a1e", "#a8692f", "#ffd9a8"],
        python: ["#1d3f6e", "#3a76b8", "#ffd65c"],
        uiux: ["#4b2a6b", "#a2508f", "#ffd1ec"],
        c: ["#26354d", "#46638f", "#cfe0ff"],
        cpp: ["#1b2f5c", "#2f5fae", "#bcd4ff"],
        dbms: ["#0f4b4a", "#1f8a83", "#bff5ee"],
        fullstack: ["#123d2c", "#2a8a5e", "#c6f4dc"],
        oop: ["#2c2a6b", "#5753b8", "#dcdaff"],
        os: ["#2b3440", "#56677c", "#dfe7f1"],
        security: ["#14303a", "#1f6b6b", "#b8fff0"],
        ml: ["#2a1f5c", "#5a3fb0", "#e4dcff"],
        general: ["#1c3b2c", "#3f8f63", "#d7f5e4"],
    };

    // course id or category words -> picture
    const BY_ID = {
        "java-programming": "java", "python-programming": "python", "ui-ux-design": "uiux",
        "c-programming": "c", "cpp-programming": "cpp", "dbms": "dbms", "full-stack-development": "fullstack",
        "object-oriented-programming": "oop", "operating-systems": "os",
    };
    const BY_WORD = [
        [/secur|cyber|network defen/i, "security"], [/machine learning|\bai\b|artificial|neural|data science/i, "ml"],
        [/design|ux|ui/i, "uiux"], [/database|sql|data/i, "dbms"], [/web|full.?stack/i, "fullstack"],
        [/system|operating/i, "os"], [/object/i, "oop"], [/python/i, "python"], [/java\b/i, "java"],
    ];

    function pictureOf(course) {
        if (BY_ID[course.id]) {
            return BY_ID[course.id];
        }
        const words = `${course.title || ""} ${course.category || ""} ${(course.tags || []).join(" ")}`;
        const found = BY_WORD.find(([pattern]) => pattern.test(words));
        return found ? found[1] : "general";
    }

    const DRAWINGS = {
        java: a => `
            <path d="M126 70h64v34a26 26 0 0 1-26 26h-12a26 26 0 0 1-26-26z" fill="${a}" opacity=".95"/>
            <path d="M190 78h8a12 12 0 0 1 0 24h-8" fill="none" stroke="${a}" stroke-width="6"/>
            <path d="M140 60c0-8 8-8 8-16M158 60c0-8 8-8 8-16M176 60c0-8 8-8 8-16" fill="none" stroke="${a}"
                  stroke-width="4" stroke-linecap="round" opacity=".7"/>
            <text x="158" y="110" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="22"
                  font-weight="700" fill="#5b3a1e">{ }</text>
            <path d="M118 136h88" stroke="${a}" stroke-width="5" stroke-linecap="round" opacity=".6"/>`,
        python: a => `
            <rect x="96" y="40" width="128" height="84" rx="10" fill="#0e2340" opacity=".55"/>
            <text x="108" y="66" font-family="JetBrains Mono, monospace" font-size="14" fill="${a}">&gt;&gt;&gt; def learn():</text>
            <text x="108" y="86" font-family="JetBrains Mono, monospace" font-size="14" fill="#fff" opacity=".85">...   return "ok"</text>
            <text x="108" y="106" font-family="JetBrains Mono, monospace" font-size="14" fill="${a}">&gt;&gt;&gt; _</text>
            <rect x="236" y="48" width="28" height="28" rx="9" fill="${a}"/>
            <rect x="252" y="64" width="28" height="28" rx="9" fill="#fff" opacity=".85"/>`,
        uiux: a => `
            <rect x="92" y="34" width="136" height="96" rx="8" fill="#fff" opacity=".92"/>
            <rect x="92" y="34" width="136" height="14" rx="8" fill="${a}"/>
            <circle cx="102" cy="41" r="2.5" fill="#4b2a6b"/><circle cx="110" cy="41" r="2.5" fill="#4b2a6b"/>
            <rect x="102" y="56" width="52" height="34" rx="4" fill="#e9d6f2"/>
            <rect x="162" y="56" width="56" height="8" rx="3" fill="#d4b8e4"/>
            <rect x="162" y="70" width="44" height="8" rx="3" fill="#e9d6f2"/>
            <rect x="102" y="98" width="116" height="8" rx="3" fill="#e9d6f2"/>
            <rect x="162" y="112" width="40" height="12" rx="6" fill="#a2508f"/>
            <path d="M232 92l18 8-8 3-3 8z" fill="${a}" stroke="#4b2a6b" stroke-width="2"/>`,
        c: a => `
            <text x="160" y="112" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="78"
                  font-weight="700" fill="${a}" opacity=".95">C</text>
            <text x="230" y="96" font-family="JetBrains Mono, monospace" font-size="34" fill="${a}" opacity=".6">;</text>
            <text x="78" y="96" font-family="JetBrains Mono, monospace" font-size="34" fill="${a}" opacity=".6">#</text>`,
        cpp: a => `
            <text x="140" y="104" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="56"
                  font-weight="700" fill="${a}">C++</text>
            <rect x="214" y="50" width="56" height="58" rx="6" fill="none" stroke="${a}" stroke-width="3"/>
            <path d="M214 68h56M214 86h56" stroke="${a}" stroke-width="2" opacity=".7"/>`,
        dbms: a => `
            <g fill="${a}" opacity=".95">
              <ellipse cx="130" cy="50" rx="34" ry="10"/>
              <path d="M96 50v20c0 6 15 10 34 10s34-4 34-10V50c0 6-15 10-34 10s-34-4-34-10z"/>
              <path d="M96 76v20c0 6 15 10 34 10s34-4 34-10V76c0 6-15 10-34 10s-34-4-34-10z" opacity=".8"/>
              <path d="M96 102v20c0 6 15 10 34 10s34-4 34-10v-20c0 6-15 10-34 10s-34-4-34-10z" opacity=".65"/>
            </g>
            <g stroke="${a}" stroke-width="2" fill="none" opacity=".85">
              <rect x="186" y="56" width="80" height="60" rx="4"/><path d="M186 76h80M186 96h80M212 56v60M240 56v60"/>
            </g>`,
        fullstack: a => `
            <rect x="96" y="34" width="128" height="26" rx="6" fill="${a}"/>
            <rect x="96" y="68" width="128" height="26" rx="6" fill="${a}" opacity=".78"/>
            <rect x="96" y="102" width="128" height="26" rx="6" fill="${a}" opacity=".58"/>
            <text x="160" y="52" text-anchor="middle" font-size="12" font-weight="700" fill="#123d2c">Browser</text>
            <text x="160" y="86" text-anchor="middle" font-size="12" font-weight="700" fill="#123d2c">Server</text>
            <text x="160" y="120" text-anchor="middle" font-size="12" font-weight="700" fill="#123d2c">Database</text>
            <path d="M240 47v68" stroke="${a}" stroke-width="3" stroke-dasharray="4 5"/>
            <path d="M234 109l6 8 6-8" fill="none" stroke="${a}" stroke-width="3"/>`,
        oop: a => `
            <rect x="130" y="30" width="60" height="30" rx="5" fill="${a}"/>
            <rect x="84" y="96" width="60" height="30" rx="5" fill="${a}" opacity=".8"/>
            <rect x="176" y="96" width="60" height="30" rx="5" fill="${a}" opacity=".8"/>
            <path d="M114 96V78h92v18M160 60v18" fill="none" stroke="${a}" stroke-width="3"/>
            <path d="M154 66l6-8 6 8" fill="${a}"/>`,
        os: a => `
            <rect x="126" y="44" width="68" height="68" rx="8" fill="none" stroke="${a}" stroke-width="4"/>
            <rect x="142" y="60" width="36" height="36" rx="4" fill="${a}"/>
            <path d="M138 36v8M160 36v8M182 36v8M138 112v8M160 112v8M182 112v8M118 56h8M118 78h8M118 100h8M194 56h8M194 78h8M194 100h8"
                  stroke="${a}" stroke-width="3" stroke-linecap="round"/>
            <rect x="220" y="56" width="44" height="8" rx="4" fill="${a}" opacity=".85"/>
            <rect x="220" y="72" width="30" height="8" rx="4" fill="${a}" opacity=".65"/>
            <rect x="220" y="88" width="38" height="8" rx="4" fill="${a}" opacity=".5"/>`,
        security: a => `
            <path d="M160 30l46 16v30c0 28-20 46-46 56-26-10-46-28-46-56V46z" fill="${a}" opacity=".92"/>
            <rect x="146" y="78" width="28" height="24" rx="4" fill="#14303a"/>
            <path d="M151 78v-8a9 9 0 0 1 18 0v8" fill="none" stroke="#14303a" stroke-width="4"/>`,
        ml: a => `
            <g stroke="${a}" stroke-width="1.6" opacity=".7">
              <path d="M110 50l50 -6M110 50l50 34M110 50l50 64M110 90l50 -46M110 90l50 -6M110 90l50 24M110 130l50 -86M110 130l50 -46M110 130l50 -16"/>
              <path d="M160 44l50 40M160 84l50 0M160 114l50 -30"/>
            </g>
            <g fill="${a}"><circle cx="110" cy="50" r="8"/><circle cx="110" cy="90" r="8"/><circle cx="110" cy="130" r="8"/>
              <circle cx="160" cy="44" r="8"/><circle cx="160" cy="84" r="8"/><circle cx="160" cy="114" r="8"/>
              <circle cx="210" cy="84" r="10"/></g>`,
        general: a => `
            <path d="M160 40l64 26-64 26-64-26z" fill="${a}"/>
            <path d="M124 80v22c0 10 16 18 36 18s36-8 36-18V80l-36 14z" fill="${a}" opacity=".8"/>
            <path d="M216 70v34" stroke="${a}" stroke-width="3"/><circle cx="216" cy="108" r="5" fill="${a}"/>`,
    };

    const ICONS = {
        java: "{ }", python: ">>>", uiux: "UX", c: "C", cpp: "C++", dbms: "DB", fullstack: "</>", oop: "OOP",
        os: "OS", security: "SEC", ml: "ML", general: "N",
    };

    function thumb(course) {
        const picture = pictureOf(course);
        const [from, to, accent] = THEMES[picture];
        const id = `crsArt-${String(course.id || picture).replace(/[^a-z0-9-]/gi, "")}`;
        return `<svg class="crs-art" viewBox="0 0 320 160" preserveAspectRatio="xMidYMid slice" aria-hidden="true"
                     focusable="false" data-picture="${picture}">
            <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stop-color="${from}"/><stop offset="1" stop-color="${to}"/></linearGradient></defs>
            <rect width="320" height="160" fill="url(#${id})"/>
            <circle cx="290" cy="20" r="60" fill="#fff" opacity=".06"/><circle cx="20" cy="150" r="46" fill="#fff" opacity=".05"/>
            ${DRAWINGS[picture](accent)}
        </svg>`;
    }

    function icon(course) {
        const picture = pictureOf(course);
        const [from, to] = THEMES[picture];
        return `<span class="crs-icon" aria-hidden="true" style="background:linear-gradient(135deg, ${from}, ${to})"
                      data-picture="${picture}">${ICONS[picture]}</span>`;
    }

    return { thumb, icon, pictureOf };
})();
