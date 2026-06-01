const _meta = document.getElementById("home-plant-meta").dataset;
const URL_SET_PLANT = _meta.urlSetPlant;
const URL_AFTER_SET = _meta.urlCustomerSelect;

function getCSRFToken() {
  const el = document.getElementById("csrfToken");
  return el ? el.value : "";
}

document.querySelectorAll(".plant-card").forEach((card) => {
  card.addEventListener("click", () => {
    const plantCode = card.getAttribute("data-plant");
    const plantName = card.getAttribute("data-plant-name") || "";

    fetch(URL_SET_PLANT, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRFToken": getCSRFToken(),
      },
      body: `plant_code=${encodeURIComponent(plantCode)}&plant_name=${encodeURIComponent(plantName)}`,
    })
      .then((res) => res.json())
      .then((res) => {
        if (res.success) {
          window.location.href = URL_AFTER_SET;
        } else {
          alert("Failed to set plant code.");
        }
      })
      .catch(() => alert("Network error while setting plant code."));
  });
});
