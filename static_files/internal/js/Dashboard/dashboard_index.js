$(document).ready(function () {
  const meta = document.getElementById("dashboard-index-meta")?.dataset;
  const urlGetMachinesByPlant = meta?.urlGetMachinesByPlant || "";

  const plantSelect = $("#plant");
  const machineSelect = $("#machineFilter");
  const selectedMachines = {};
  let machineSlimSelect = null;

  new SlimSelect({
    select: "#plant",
  });
  new SlimSelect({
    select: "#cell",
  });

  machineSlimSelect = new SlimSelect({
    select: "#machineFilter",
  });

  plantSelect.on("change", function () {
    const selectedPlant = plantSelect.val();

    machineSlimSelect.setData([{ text: "Select a Machine", value: "", disabled: true, selected: true }]);

    $(".dashboard-card").hide();

    if (!urlGetMachinesByPlant) return;

    $.ajax({
      url: urlGetMachinesByPlant,
      type: "POST",
      dataType: "json",
      data: {
        plant_code: selectedPlant,
      },
      success: function (data) {
        if (data.machines && Array.isArray(data.machines)) {
          selectedMachines[selectedPlant] = data.machines;

          const machineOptions = data.machines.map((machine) => ({
            text: machine.machine_name,
            value: machine.machine_name,
          }));
          machineSlimSelect.setData([
            { text: "Select a Machine", value: "", disabled: true, selected: true },
            ...machineOptions,
          ]);
        } else {
          alert("Error: Unable to fetch machine data.");
        }
      },
      error: function () {
        alert("An error occurred while fetching machines.");
      },
    });
  });

  machineSelect.on("change", function () {
    const filterValue = machineSelect.val();

    if (filterValue) {
      filterMachine();
      machineSlimSelect.set("");
    }
  });

  function filterMachine() {
    const filterValue = machineSelect.val();
    const cards = $(".dashboard-card");
    cards.each(function () {
      $(this).hide();
    });

    if (filterValue) {
      const selectedCard = $(".dashboard-card[data-machine='" + filterValue + "']");
      if (selectedCard.length) {
        selectedCard.show();
      }
    }
  }
});

$(document).ready(function () {
  $(".progress-bar").each(function () {
    const percentage = parseFloat($(this).attr("aria-valuenow"));
    let progressBarWidth = "25%";

    if (percentage >= 50) {
      progressBarWidth = "50%";
    } else if (percentage >= 100) {
      progressBarWidth = "100%";
    }

    $(this).css("width", progressBarWidth);
  });
});
