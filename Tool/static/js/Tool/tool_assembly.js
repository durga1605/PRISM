document.addEventListener("DOMContentLoaded", () => {
  new SlimSelect({
    select: "#partno",
  });
});

function addProcess() {
  const container = document.querySelector(".component-container");
  const newContainer = container.cloneNode(true);

  newContainer.querySelectorAll("input").forEach((input) => (input.value = ""));
  newContainer.querySelectorAll("select").forEach((select) => (select.selectedIndex = 0));

  document.getElementById("component-containers").appendChild(newContainer);
}

function removeContainer(button) {
  const container = button.closest(".component-container");
  const containers = document.querySelectorAll(".component-container");
  if (containers.length > 1) {
    container.remove();
  } else {
    Swal.fire({
      icon: "warning",
      title: "Required!",
      text: "At least one component container is required.",
    });
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const form = document.querySelector("form");
  if (!form) return;
  form.addEventListener("submit", function (e) {
    e.preventDefault();
    const el = this;
    Swal.fire({
      title: "Are you sure?",
      text: "Do you want to save this Tool Set?",
      icon: "question",
      showCancelButton: true,
      confirmButtonColor: "#3085d6",
      cancelButtonColor: "#d33",
      confirmButtonText: "Yes, save it!",
    }).then((result) => {
      if (result.isConfirmed) {
        HTMLFormElement.prototype.submit.call(el);
      }
    });
  });
});
