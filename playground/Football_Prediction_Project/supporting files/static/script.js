function formatOrdinalDateOnly(dt) {
  const day = dt.getDate();
  const suffix =
    day >= 11 && day <= 13
      ? "th"
      : { 1: "st", 2: "nd", 3: "rd" }[day % 10] || "th";
  const month = dt.toLocaleString(undefined, { month: "short" });
  const year = dt.getFullYear();
  return `${day}${suffix} ${month}, ${year}`;
}

function formatOrdinalLocal(isoUtc) {
  const dt = new Date(isoUtc);
  if (Number.isNaN(dt.getTime())) return null;

  const dateStr = formatOrdinalDateOnly(dt);
  if (isoUtc.endsWith("T00:00:00Z")) {
    return `${dateStr} (Time TBD)`;
  }

  const timeParts = new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
    timeZoneName: "short",
  }).formatToParts(dt);

  const getPart = (type) =>
    (timeParts.find((p) => p.type === type) || {}).value || "";
  const timeStr = `${getPart("hour")}:${getPart("minute")} ${getPart("dayPeriod").toUpperCase()} ${getPart("timeZoneName")}`.trim();
  return `${dateStr} at ${timeStr}`;
}

const lastUpdatedBadge = document.getElementById("lastUpdatedBadge");
if (lastUpdatedBadge) {
  const formatted = formatOrdinalLocal(lastUpdatedBadge.getAttribute("data-utc"));
  if (formatted) {
    lastUpdatedBadge.textContent = `Data fetched: ${formatted}`;
  }
}

document.querySelectorAll(".local-time[data-utc]").forEach((el) => {
  const formatted = formatOrdinalLocal(el.getAttribute("data-utc"));
  if (formatted) {
    el.textContent = formatted;
  }
});

document.querySelectorAll(".gameweek-section").forEach((section) => {
  const gwDatesEl = section.querySelector(".gw-dates");
  if (!gwDatesEl) return;

  const dates = Array.from(section.querySelectorAll(".local-time[data-utc]"))
    .map((el) => new Date(el.getAttribute("data-utc")))
    .filter((d) => !Number.isNaN(d.getTime()))
    .sort((a, b) => a - b);

  if (dates.length > 0) {
    const first = formatOrdinalDateOnly(dates[0]);
    const last = formatOrdinalDateOnly(dates[dates.length - 1]);
    gwDatesEl.textContent = first === last ? first : `${first} to ${last}`;
  }
});

const coll = document.getElementsByClassName("collapsible");

for (let i = 0; i < coll.length; i++) {
  coll[i].addEventListener("click", function () {
    this.classList.toggle("active");
    const panel = this.nextElementSibling;
    panel.style.display = panel.style.display === "block" ? "none" : "block";
  });
}

const searchInput = document.getElementById("teamSearch");
if (searchInput) {
  searchInput.addEventListener("input", function () {
    const query = this.value.trim().toLowerCase();
    const sections = document.querySelectorAll("#matchesGrid .gameweek-section");
    sections.forEach((section) => {
      const cards = section.querySelectorAll(".game");
      let visibleCount = 0;
      cards.forEach((card) => {
        const teams = card.getAttribute("data-teams") || "";
        const match = teams.includes(query);
        card.style.display = match ? "" : "none";
        if (match) visibleCount++;
      });
      section.style.display = visibleCount > 0 ? "" : "none";
    });
  });
}

const refreshBtn = document.getElementById("refreshBtn");
const refreshStatus = document.getElementById("refreshStatus");
if (refreshBtn && refreshStatus) {
  refreshBtn.addEventListener("click", async function () {
    refreshBtn.disabled = true;
    refreshBtn.textContent = "Updating...";
    refreshStatus.className = "refresh-status info";
    refreshStatus.textContent = "Fetching latest 2026-27 matches and retraining model (~30 seconds)...";

    try {
      const res = await fetch("/refresh", { method: "POST" });
      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.message || "Failed to refresh predictions.");
      }
      refreshStatus.className = "refresh-status success";
      refreshStatus.textContent = "Predictions updated! Reloading dashboard...";
      window.location.reload();
    } catch (err) {
      refreshStatus.className = "refresh-status error";
      refreshStatus.textContent = "Error: " + err.message;
      refreshBtn.disabled = false;
      refreshBtn.textContent = "Get Latest Data";
    }
  });
}
