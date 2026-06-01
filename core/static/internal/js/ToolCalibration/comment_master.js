(function () {
  const meta = document.getElementById("comments-master-meta")?.dataset || {};
  const csrftoken = meta.csrfToken || "";
  const urlCommentsMaster = meta.urlCommentsMaster || "";
  const urlUpdateComment = meta.urlUpdateComment || "";
  const urlDeleteComment = meta.urlDeleteComment || "";

  const table = new Tabulator("#commentsTable", {
    layout: "fitColumns",
    maxHeight: "420px",
    placeholder: "No Comments Found",

    columns: [
      { title: "S.NO", formatter: "rownum", width: 70 },
      { title: "COMMENT", field: "comment" },
      {
        title: "ACTION",
        hozAlign: "center",
        width: 170,
        formatter: () => `
                    <button class="btn btn-primary btn-xs edit">Edit</button>
                    <button class="btn btn-danger btn-xs delete ms-1">Delete</button>
                `,
        cellClick: (e, cell) => {
          const row = cell.getRow();
          const data = row.getData();

          if (e.target.classList.contains("edit")) {
            editComment(row, data);
          }
          if (e.target.classList.contains("delete")) {
            deleteComment(row, data);
          }
        },
      },
    ],
  });

  function loadComments() {
    $.get(`${urlCommentsMaster}?ajax=1`, (resp) => {
      table.setData(resp.rows);
    });
  }
  loadComments();

  document.getElementById("commentInputs").addEventListener("click", (e) => {
    if (e.target.classList.contains("add-btn")) {
      const row = document.createElement("div");
      row.className = "input-group mb-2 comment-row";
      row.innerHTML = `
                <input type="text"
                       class="form-control form-control-sm comment-input"
                       placeholder="ENTER COMMENT">
                <button type="button" class="btn btn-danger remove-btn">×</button>
            `;
      document.getElementById("commentInputs").appendChild(row);
    }

    if (e.target.classList.contains("remove-btn")) {
      e.target.closest(".comment-row").remove();
    }
  });

  document.getElementById("saveCommentsBtn").addEventListener("click", () => {
    const inputs = document.querySelectorAll(".comment-input");
    const comments = [];

    inputs.forEach((input) => {
      const val = input.value.trim();
      if (val) {
        comments.push({ comment: val });
      }
    });

    if (!comments.length) {
      Swal.fire("Required", "Enter at least one comment", "warning");
      return;
    }

    fetch(urlCommentsMaster, {
      method: "POST",
      headers: {
        "X-CSRFToken": csrftoken,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ comments }),
    }).then(() => {
      Swal.fire("Saved", "Comments saved successfully", "success");

      document.getElementById("commentInputs").innerHTML = `
                <div class="input-group mb-2 comment-row">
                    <input type="text"
                           class="form-control form-control-sm comment-input"
                           placeholder="ENTER COMMENT">
                    <button type="button" class="btn btn-success add-btn">+</button>
                </div>
            `;

      loadComments();
    });
  });

  function editComment(row, data) {
    Swal.fire({
      title: "Edit Comment",
      input: "text",
      inputValue: data.comment,
      showCancelButton: true,
      confirmButtonText: "Update",
      confirmButtonColor: "#198754",
      didOpen: () => {
        const input = Swal.getInput();
        input.value = input.value.toUpperCase();
        input.addEventListener("input", () => {
          input.value = input.value.toUpperCase();
        });
      },
      preConfirm: (val) => {
        if (!val) Swal.showValidationMessage("Comment required");
        return val.toUpperCase();
      },
    }).then((result) => {
      if (!result.isConfirmed) return;

      fetch(urlUpdateComment, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}&comment=${result.value}`,
      }).then(() => {
        row.update({ comment: result.value });
        Swal.fire("Updated", "Comment updated", "success");
      });
    });
  }

  function deleteComment(row, data) {
    Swal.fire({
      title: "Delete Comment?",
      icon: "warning",
      showCancelButton: true,
      confirmButtonColor: "#dc3545",
      confirmButtonText: "Delete",
    }).then((result) => {
      if (!result.isConfirmed) return;

      fetch(urlDeleteComment, {
        method: "POST",
        headers: {
          "X-CSRFToken": csrftoken,
          "Content-Type": "application/x-www-form-urlencoded",
        },
        body: `id=${data.id}`,
      }).then(() => {
        row.delete();
        Swal.fire("Deleted", "", "success");
      });
    });
  }

  function forceUpperCase(el) {
    el.addEventListener("input", function () {
      this.value = this.value.toUpperCase();
    });
  }

  document.querySelectorAll(".comment-input").forEach(forceUpperCase);

  document.getElementById("commentInputs").addEventListener("click", (e) => {
    if (e.target.classList.contains("add-btn")) {
      setTimeout(() => {
        document.querySelectorAll(".comment-input").forEach(forceUpperCase);
      }, 50);
    }
  });
})();
