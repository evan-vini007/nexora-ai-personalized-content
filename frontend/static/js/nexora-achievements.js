/* =========================================================
   NEXORA ACHIEVEMENTS
   ---------------------------------------------------------
   The streak chip in the top bar and the Achievements page
   (#/achievements): current and longest streak, today's goal, the
   activity calendar, streak milestones, badges (earned and locked, with
   how to earn them) and recent qualifying activity.

   Everything is computed on the server from verified records
   (achievements.py): opening this page or any other never counts. The
   browser only says which time zone it is in, so "today" is the
   learner's own day.
   ========================================================= */

const NexoraAchievements = (() => {

    const $ = id => document.getElementById(id);
    const esc = text => escapeHtml(text);
    const KIND_NAMES = { lesson: "Lesson completed", practice: "Quiz submitted", assessment: "Assessment submitted" };

    function browserZone() {
        try {
            return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
        }
        catch (error) {
            return "";
        }
    }

    async function api(path) {
        const zone = browserZone();
        const url = `${path}${zone ? `${path.includes("?") ? "&" : "?"}tz=${encodeURIComponent(zone)}` : ""}`;
        const response = await fetch(url, { headers: { Accept: "application/json" } });
        const body = await response.json().catch(() => null);
        if (!response.ok || !body) {
            throw new Error((body && body.error) || `Server returned ${response.status}`);
        }
        return body;
    }

    const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    const activities = n => `${n} ${n === 1 ? "activity" : "activities"}`;
    const day = iso => new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });


    /* ================= THE CHIP ================= */

    async function refreshChip() {
        const chip = $("streakChip");
        if (!chip) {
            return;
        }
        try {
            const s = await api("/api/v1/me/streak");
            chip.hidden = false;
            chip.classList.toggle("is-active", s.active_today);
            chip.classList.toggle("is-risk", s.at_risk);
            $("streakChipCount").textContent = s.current;
            chip.title = s.active_today
                ? `${plural(s.current, "day")} in a row. Today counts.`
                : s.current ? `${plural(s.current, "day")} in a row. Learn today to keep it.`
                    : "No streak yet. Complete a lesson, a quiz or an assessment to start one.";
            chip.setAttribute("aria-label", `Learning streak: ${plural(s.current, "day")}. ${chip.title}`);
        }
        catch (error) {
            chip.hidden = true;
        }
    }


    /* ================= THE PAGE ================= */

    function calendarHtml(cells) {
        const max = Math.max(1, ...cells.map(c => c.count));
        const weeks = [];
        for (let i = 0; i < cells.length; i += 7) {
            weeks.push(cells.slice(i, i + 7));
        }
        return `
            <div class="ach-calendar" role="img" aria-label="Activity over the last ${weeks.length} weeks">
                ${weeks.map(week => `<div class="ach-week">${week.map(c => {
                    const level = c.count ? Math.min(4, Math.ceil(4 * c.count / max)) : 0;
                    return `<span class="ach-day l${level}" title="${esc(day(c.date))}: ${c.count ? activities(c.count) : "no activity"}"></span>`;
                }).join("")}</div>`).join("")}
            </div>
            <div class="ach-legend" aria-hidden="true">Less <span class="ach-day l0"></span><span class="ach-day l1"></span>
                <span class="ach-day l2"></span><span class="ach-day l3"></span><span class="ach-day l4"></span> More</div>`;
    }

    function badgeHtml(b) {
        const pct = Math.round(100 * b.progress.have / b.progress.need);
        return `
            <li class="ach-badge${b.earned ? " earned" : ""}">
                <span class="ach-medal" aria-hidden="true">
                    <svg class="icon"><use href="#${b.earned ? "i-award" : "i-lock"}"></use></svg>
                </span>
                <div class="ach-badge-text">
                    <strong>${esc(b.title)}</strong>
                    <span>${esc(b.description)}</span>
                    ${b.earned
                        ? `<span class="ach-earned">Earned ${esc(day(b.awarded_at))}</span>`
                        : `<span class="ach-progress"><span class="jr-meter"><span style="width:${pct}%"></span></span>
                               ${b.progress.have} / ${b.progress.need}</span>`}
                </div>
            </li>`;
    }

    async function show() {
        const box = $("achievementsBody");
        box.innerHTML = `<p class="lx-muted">Loading your achievements…</p>`;
        try {
            const a = await api("/api/v1/me/achievements");
            const s = a.streak;
            const groups = [...new Set(a.badges.map(b => b.group))];
            const earned = a.badges.filter(b => b.earned).length;
            box.innerHTML = `
                ${a.learner_kind === "guest" ? `<p class="acc-guest-note ach-guest">Your streak and badges are kept in this
                    browser while you learn as a guest. <button type="button" class="acc-link" data-acc="signup">Sign up</button>
                    to keep them on any device.</p>` : ""}
                <section class="ach-top">
                    <div class="card ach-stat ach-streak${s.active_today ? " is-active" : ""}">
                        <svg class="icon" aria-hidden="true"><use href="#i-flame"></use></svg>
                        <span class="ach-num">${s.current}</span>
                        <span class="ach-label">day${s.current === 1 ? "" : "s"} · current streak</span>
                    </div>
                    <div class="card ach-stat">
                        <span class="ach-num">${s.longest}</span>
                        <span class="ach-label">longest streak</span>
                    </div>
                    <div class="card ach-stat">
                        <span class="ach-num">${a.active_days}</span>
                        <span class="ach-label">active day${a.active_days === 1 ? "" : "s"}</span>
                    </div>
                    <div class="card ach-stat ach-goal${a.goal.met ? " met" : ""}">
                        <span class="ach-goal-mark" aria-hidden="true">${a.goal.met ? "✓" : `${a.goal.done}/${a.goal.target}`}</span>
                        <span class="ach-label"><strong>Today's goal</strong> ${esc(a.goal.text)}${a.goal.met ? " · done" : ""}</span>
                    </div>
                </section>
                <p class="ach-feedback" role="status">${esc(s.feedback)}${s.next_milestone
                    ? ` Next milestone: ${s.next_milestone} days.` : ""}</p>

                <div class="ach-layout">
                    <section class="card ach-section" aria-labelledby="achCal">
                        <h3 id="achCal" class="lx-title">Activity</h3>
                        ${calendarHtml(a.calendar)}
                        <p class="lx-muted ach-rule">Counts: ${a.rules.qualifying.map(esc).join(" · ")}. ${esc(a.rules.not_counted)}
                            Days follow your time zone (${esc(a.timezone)}).</p>
                    </section>
                    <section class="card ach-section" aria-labelledby="achMs">
                        <h3 id="achMs" class="lx-title">Streak milestones</h3>
                        <ol class="ach-milestones">${a.milestones.map(m => `
                            <li class="${m.reached ? "reached" : ""}"><span>${m.days}</span> days${m.reached ? " · reached" : ""}</li>`).join("")}
                        </ol>
                    </section>
                </div>

                <section class="ach-section" aria-labelledby="achBadges">
                    <div class="home-section-head">
                        <h3 id="achBadges" class="home-h3">Badges</h3>
                        <span class="lx-muted">${earned} of ${a.badges.length} earned</span>
                    </div>
                    ${groups.map(g => `
                        <h4 class="ach-group">${esc(g)}</h4>
                        <ul class="ach-badges">${a.badges.filter(b => b.group === g).map(badgeHtml).join("")}</ul>`).join("")}
                </section>

                <section class="card ach-section" aria-labelledby="achRecent">
                    <h3 id="achRecent" class="lx-title">Recent activity</h3>
                    ${a.recent.length ? `<ul class="ach-recent">${a.recent.map(r => `
                        <li><span class="ach-kind ach-k-${esc(r.kind)}">${esc(KIND_NAMES[r.kind] || r.kind)}</span>
                            <span class="ach-recent-title">${esc(r.title)}</span>
                            <span class="lx-muted">${esc(day(r.local_date))}</span></li>`).join("")}</ul>`
                        : `<p class="lx-muted">Nothing yet. <a href="#/courses">Start a course</a> or take a quiz under any answer.</p>`}
                </section>`;
            // the latest weeks first in view on a narrow screen
            const cal = box.querySelector(".ach-calendar");
            if (cal) {
                cal.scrollLeft = cal.scrollWidth;
            }
        }
        catch (error) {
            box.innerHTML = `<div class="crs-empty" role="alert"><p>Your achievements could not be loaded: ${esc(error.message)}</p></div>`;
        }
    }

    return { refreshChip, show };

})();
