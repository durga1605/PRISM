document.addEventListener("DOMContentLoaded", function () {
  console.log("Prepacking JS loaded");

  const fetchBtn = document.getElementById("fetch_sap");

  console.log("Fetch button:", fetchBtn);

  if (!fetchBtn) {
    console.error("fetch_sap button NOT found");
    return;
  }

  fetchBtn.addEventListener("click", function (event) {
    event.preventDefault();

    console.log("FETCH BUTTON CLICKED");

    const process = document.getElementById("process_select").value;

    const material = document.getElementById("material_code").value;

    console.log("Process:", process);
    console.log("Material:", material);

    if (!process || !material) {
      Swal.fire({
        icon: "warning",
        title: "Missing Data",
        text: "Please select process and enter material code",
      });

      return;
    }

    const meta = document.getElementById("prepacking-master-meta").dataset;

    const URL_FETCH = meta.urlFetch;
    const CSRF = meta.csrfToken;

    console.log("URL_FETCH:", URL_FETCH);

    fetch(URL_FETCH, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": CSRF,
      },
      body: JSON.stringify({
        process_name: process,
        material_code: material,
      }),
    })
      .then(function (response) {
        console.log("Response status:", response.status);

        if (!response.ok) {
          throw new Error("HTTP Error: " + response.status);
        }

        return response.json();
      })
      .then(function (data) {
        console.log("SAP RESPONSE:", data);

        if (data.bapi_result && data.bapi_result.length > 0) {
          console.log("SAP records received:", data.bapi_result.length);
        } else {
          console.warn("SAP returned empty bapi_result");

          Swal.fire({
            icon: "info",
            title: "No Data",
            text: "No sequence found for this process and material.",
          });
        }
      })
      .catch(function (error) {
        console.error("FETCH ERROR:", error);

        Swal.fire({
          icon: "error",
          title: "Fetch Failed",
          text: error.message,
        });
      });
  });
});
