(function () {
  const meta = document.getElementById("wip-notification-dashboard-meta")?.dataset;
  const postUrl = meta?.postUrl || "";
  const csrfToken = meta?.csrfToken || "";

  document.getElementById("partno")?.addEventListener("change", function () {
    const partnoId = this.value;
    if (!partnoId || !postUrl) return;

    fetch(postUrl, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ partno_id: partnoId }),
    })
      .then((response) => {
        if (!response.ok) {
          throw new Error(`HTTP error! status: ${response.status}`);
        }
        return response.json();
      })
      .then((data) => {
        const totalQty = document.getElementById("total_qty");
        const plannedQty = document.getElementById("planned_qty");
        const totalBalance = document.getElementById("total_balance");
        const salesBalance = document.getElementById("sales_balance");
        const montlySales = document.getElementById("montly_sales");
        if (totalQty) totalQty.textContent = data.total_qty;
        if (plannedQty) plannedQty.textContent = data.planned_qty;
        if (totalBalance) totalBalance.textContent = data.total_balance;
        if (salesBalance) salesBalance.textContent = data.sales_balance;
        if (montlySales) montlySales.textContent = data.sales_balance;

        const tableBody = document.getElementById("data-table");
        if (!tableBody) return;
        tableBody.innerHTML = "";
        (data.data || []).forEach((item) => {
          const row = `
                    <tr>
                        <td>${item.partno.part_name}</td>
                        <td>${item.total_qty}</td>
                        <td>${item.planned_qty_per_month}</td>
                        <td>${item.sales_qty}</td>
                        <td>${item.montly_sales}</td>
                    </tr>
                `;
          tableBody.innerHTML += row;
        });
      })
      .catch((error) => {
        console.error("Error:", error);
      });
  });
})();
