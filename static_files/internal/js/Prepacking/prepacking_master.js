const _meta = document.getElementById("prepacking-master-meta").dataset;
const URL_FETCH = _meta.urlFetch;
const URL_SAVE = _meta.urlSave;
const CSRF = _meta.csrfToken;

document.addEventListener("DOMContentLoaded", function () {
  const tbody = document.getElementById("bapi_table_body");
  const processTableBody = document.querySelector("#process_table tbody");
  const saveBtn = document.getElementById("submit_sequence");

  let viewMode = false;
  let currentSequence = [];

  function populateSequenceTable(data) {
    tbody.innerHTML = "";

    if (!data || data.length === 0) {
      document.getElementById("bapi_table_container").classList.add("d-none");
      document.getElementById("empty_msg").style.display = "block";
      return;
    }

    currentSequence = data;

    data.forEach((r, i) => {
      tbody.innerHTML += `
        <tr>
          <td>${i + 1}</td>
          <td>${r.MATERIAL}</td>
          <td>${r.WORK_CENTER}</td>
          <td>${r.DESCRIPTION}</td>
        </tr>`;
    });

    document.getElementById("bapi_table_container").classList.remove("d-none");
    document.getElementById("empty_msg").style.display = "none";
    saveBtn.style.display = viewMode ? "none" : "inline-block";
  }

  document.getElementById("fetch_sap").onclick = function () {
    const process = document.getElementById("process_select").value;
    const material = document.getElementById("material_code").value;

    if (!process || !material) {
      Swal.fire({
        icon: "warning",
        title: "Missing Data",
        text: "Please select process and enter material code",
      });
      return;
    }

    viewMode = false;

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
      .then((r) => r.json())
      .then((data) => populateSequenceTable(data.bapi_result));
  };

  saveBtn.onclick = function () {
    const process = document.getElementById("process_select").value;
    if (!currentSequence.length) return;

    fetch(URL_SAVE, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": CSRF,
      },
      body: JSON.stringify({
        process_name: process,
        processseq: currentSequence,
      }),
    })
      .then((r) => r.json())
      .then((res) => {
        if (res.success) {
          Swal.fire({
            icon: "success",
            title: "Saved",
            text: "Pre-packing process saved successfully",
          });

          document.getElementById("bapi_table_container").classList.add("d-none");
          saveBtn.style.display = "none";
          document.getElementById("empty_msg").style.display = "block";

          let row = Array.from(processTableBody.rows).find(
            (r) => r.querySelector(".process-name").innerText === process,
          );

          if (row) {
            row.querySelector(".process-count").innerText = currentSequence.length;
          } else {
            const newRow = document.createElement("tr");
            newRow.innerHTML = `
            <td>${processTableBody.rows.length + 1}</td>
            <td class="process-name">${process}</td>
            <td class="process-count">${currentSequence.length}</td>
            <td>
              <button class="btn btn-info btn-sm view-sequence"
                      data-process="${process}">
                View Sequence
              </button>
            </td>`;
            processTableBody.appendChild(newRow);
            attachViewButtons();
          }
        } else {
          Swal.fire({
            icon: "error",
            title: "Error",
            text: res.error,
          });
        }
      });
  };

  function attachViewButtons() {
    document.querySelectorAll(".view-sequence").forEach((btn) => {
      btn.onclick = function () {
        const processName = this.dataset.process;
        document.getElementById("process_select").value = processName;
        viewMode = true;

        fetch(URL_FETCH, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": CSRF,
          },
          body: JSON.stringify({
            process_name: processName,
            material_code: "",
          }),
        })
          .then((r) => r.json())
          .then((data) => populateSequenceTable(data.bapi_result));
      };
    });
  }

  attachViewButtons();
});
