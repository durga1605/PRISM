(function () {

  function getCsrf() {

    var el = document.getElementById("csrfToken");

    return el ? el.value : "";

  }



  function getPlantCode() {

    var root = document.querySelector(".module-settings-page");

    return root ? root.getAttribute("data-plant-code") || "" : "";

  }



  function setStatus(card, enabled) {

    var status = card.querySelector(".module-settings-status");

    if (!status) return;

    status.textContent = enabled

      ? "Enabled in navbar"

      : "Hidden from navbar";

    status.classList.toggle("text-success", enabled);

    status.classList.toggle("text-secondary", !enabled);

  }



  document.querySelectorAll(".module-toggle").forEach(function (input) {

    input.addEventListener("change", function () {

      var key = input.getAttribute("data-module-key");

      var enabled = input.checked;

      var card = input.closest(".module-settings-card");

      var root = document.querySelector(".module-settings-page");

      var url = root ? root.getAttribute("data-api-toggle") : "";

      var plantCode = getPlantCode();



      input.disabled = true;



      fetch(url, {

        method: "POST",

        headers: {

          "Content-Type": "application/json",

          "X-CSRFToken": getCsrf(),

        },

        body: JSON.stringify({

          module_key: key,

          enabled: enabled,

          plant_code: plantCode,

        }),

      })

        .then(function (res) {

          return res.json().then(function (data) {

            return { ok: res.ok, data: data };

          });

        })

        .then(function (result) {

          if (!result.ok) {

            input.checked = !enabled;

            alert(result.data.error || "Could not update module");

            return;

          }

          if (card) setStatus(card, enabled);

        })

        .catch(function () {

          input.checked = !enabled;

          alert("Network error");

        })

        .finally(function () {

          input.disabled = false;

        });

    });

  });

})();

