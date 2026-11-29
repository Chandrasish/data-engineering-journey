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
