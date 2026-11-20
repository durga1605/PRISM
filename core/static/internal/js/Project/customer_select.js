const _meta = document.getElementById("customer-select-meta").dataset;
const URL_SET_CUSTOMER = _meta.urlSetCustomer || "";
const URL_MACHINE_DASHBOARD = _meta.urlMachineDashboard || "";

function getCSRFToken() {
  const el = document.getElementById("csrfToken");
  return el ? el.value : "";
}

document.querySelectorAll(".customer-card").forEach((card) => {
  card.addEventListener("click", () => {
    const customerName = card.getAttribute("data-customer-name") || "";

    fetch(URL_SET_CUSTOMER, {
      method: "POST",
      headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRFToken": getCSRFToken(),
      },
      body: `customer_name=${encodeURIComponent(customerName)}`,
    })
      .then((res) => res.json())
      .then((res) => {
        if (res.success) {
          window.location.href = URL_MACHINE_DASHBOARD;
        } else {
          console.error("Failed to set customer:", res);
        }
      })
      .catch((error) => {
        console.error("Error setting customer:", error);
      });
  });
});
