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
