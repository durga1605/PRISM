/* global jQuery, bootstrap, Swal */
(function () {
  "use strict";

  var BLOCK = ".mail-config-block";

  function getCsrf() {
    const el = document.getElementById("csrfToken");
    return el ? el.value : "";
  }

  function dataApi(root, key) {
    return root.getAttribute("data-api-" + key) || "";
  }

  function cellEmails(data, type) {
    if (data === "—" || data === "–" || !data) {
      return "—";
    }
    if (type === "sort" || type === "type") {
      return data;
    }
    const parts = String(data)
      .split(",")
      .map(function (s) {
        return s.trim();
      })
      .filter(function (p) {
        return p;
      });
    if (!parts.length) {
      return "—";
    }
    return jQuery.map(parts, function (p) {
      return jQuery("<div>").text(p).html();
    }).join("<br>");
  }

  function activeBadge(flag) {
    if (flag) {
      return '<span class="badge bg-success-subtle text-success border border-success-subtle px-2 py-1">Active</span>';
    }
    return '<span class="badge bg-secondary-subtle text-secondary border border-secondary-subtle px-2 py-1">Inactive</span>';
  }

  function showModal() {
    const m = document.getElementById("ecEditModal");
    if (window.bootstrap && m) {
      window.bootstrap.Modal.getOrCreateInstance(m).show();
    } else if (jQuery && jQuery.fn) {
      jQuery("#ecEditModal").modal("show");
    }
  }

  function hideModal() {
    const m = document.getElementById("ecEditModal");
    if (window.bootstrap && m) {
      const inst = window.bootstrap.Modal.getInstance(m);
      if (inst) {
        inst.hide();
      }
    } else if (jQuery) {
      jQuery("#ecEditModal").modal("hide");
    }
  }

  function normalizeRow(r) {
    if (!r || typeof r !== "object" || Array.isArray(r)) {
      return null;
    }
    return {
      plant_code: (r.plant_code || "").toString().trim(),
      plant_name: (r.plant_name || "").toString().trim(),
      to_emails: r.to_emails ? String(r.to_emails) : "—",
      cc_emails: r.cc_emails ? String(r.cc_emails) : "—",
      is_active: r.is_active === undefined ? true : !!r.is_active,
    };
  }

  function loadTableForBlock(root, block) {
    if (!root || !block) {
      return;
    }
    const category = block.getAttribute("data-mail-category");
    if (!category) {
      return;
    }
    const $t = jQuery(block).find("table").first();
    if (!$t.length) {
      return;
    }
    const loadSeq = (($t.data("ecLoadSeq") || 0) + 1);
    $t.data("ecLoadSeq", loadSeq);
    const pending = $t.data("ecXhr");
    if (pending && pending.readyState !== 4) {
      pending.abort();
    }
    if (jQuery.fn.DataTable && jQuery.fn.DataTable.isDataTable($t)) {
      $t.DataTable().clear().destroy();
    }
    const xhr = jQuery
      .getJSON(dataApi(root, "rows"), { category: category })
      .done(function (res) {
        if (($t.data("ecLoadSeq") || 0) !== loadSeq) {
          return;
        }
        if (jQuery.fn.DataTable && jQuery.fn.DataTable.isDataTable($t)) {
          $t.DataTable().clear().destroy();
        }
        const sessionPlant = (res && res.session_plant_code) || window.SESSION_PLANT || "";
        const isAdmin = !!(res && res.is_admin) || !!window.EMAIL_IS_ADMIN;
        const rowsRaw = (res && Array.isArray(res.rows)) ? res.rows : [];
        let rows = rowsRaw
          .map(normalizeRow)
          .filter(function (x) { return !!x; });

        if (!isAdmin) {
          if (sessionPlant) {
            const hit = rows.find(function (x) { return x.plant_code === sessionPlant; });
            if (hit) {
              rows = [hit];
            } else {
              rows = [{
                plant_code: sessionPlant,
                plant_name: (window.SESSION_PLANT_NAME || ("PLANT " + sessionPlant)),
                to_emails: "—",
                cc_emails: "—",
                is_active: true,
              }];
            }
          } else if (rows.length > 1) {
            rows = [rows[0]];
          }
        }

        if (!(jQuery.fn && jQuery.fn.DataTable)) {
          const body = rows.map(function (r) {
            return (
              "<tr>" +
              "<td>" + (r.plant_code || "—") + "</td>" +
              "<td>" + (r.plant_name || "—") + "</td>" +
              "<td>" + cellEmails(r.to_emails || "—") + "</td>" +
              "<td>" + cellEmails(r.cc_emails || "—") + "</td>" +
              "<td class='text-center'>" + activeBadge(r.is_active) + "</td>" +
              "<td class='text-center'><button type='button' class='btn btn-sm btn-primary ec-mail-edit' data-plant-code='" +
              (r.plant_code || "") + "'>Edit</button></td>" +
              "</tr>"
            );
          }).join("");
          $t.find("tbody").html(body || "<tr><td colspan='6'>No data</td></tr>");
          return;
        }

        $t.DataTable({
          data: rows,
          columns: [
            { title: "PLANT CODE", data: "plant_code", className: "text-break", defaultContent: "—" },
            { title: "PLANT NAME", data: "plant_name", className: "text-break", defaultContent: "—" },
            {
              title: "TO EMAILS",
              data: "to_emails",
              className: "text-break",
              defaultContent: "—",
              render: function (d, t) {
                return cellEmails(d, t);
              },
            },
            {
              title: "CC EMAILS",
              data: "cc_emails",
              className: "text-break",
              defaultContent: "—",
              render: function (d, t) {
                return cellEmails(d, t);
              },
            },
            {
              title: "ACTIVE",
              data: "is_active",
              className: "text-center",
              orderable: true,
              searchable: false,
              render: function (d, t) {
                if (t === "sort" || t === "type") {
                  return d ? 1 : 0;
                }
                return activeBadge(!!d);
              },
            },
            {
              data: "plant_code",
              title: "ACTION",
              className: "text-center",
              orderable: false,
              searchable: false,
              render: function (code) {
                return (
                  '<button type="button" class="btn btn-sm btn-primary ec-mail-edit" data-plant-code="' +
                  jQuery("<div>").text(code || "").html() +
                  '">Edit</button>'
                );
              },
            },
          ],
          pageLength: 10,
          lengthMenu: [10, 25, 50, 100],
          order: [[0, "asc"]],
          autoWidth: true,
          createdRow: function (tr, r) {
            if (r.plant_code === sessionPlant) {
              jQuery(tr).addClass("table-primary");
            }
          },
        });
      })
      .fail(function () {
        if (($t.data("ecLoadSeq") || 0) !== loadSeq) {
          return;
        }
        if (jQuery.fn.DataTable && jQuery.fn.DataTable.isDataTable($t)) {
          $t.DataTable().destroy();
        }
        $t
          .find("tbody")
          .html(
            '<tr><td colspan="6" class="text-danger">Failed to load data.</td></tr>'
          );
      });
    $t.data("ecXhr", xhr);
  }

  window.addEventListener("load", function () {
    if (typeof jQuery === "undefined" || !jQuery.fn) {
      return;
    }
    if (jQuery.fn.dataTable && jQuery.fn.dataTable.ext) {
      jQuery.fn.dataTable.ext.errMode = "none";
    }
    const root = document.getElementById("emailPageRoot");
    if (!root) {
      return;
    }

    jQuery("#emailPageRoot").on("click", ".ec-mail-edit", function (ev) {
      const plantCode = jQuery(ev.currentTarget).data("plant-code");
      const block = jQuery(ev.currentTarget)
        .closest("table")
        .closest(BLOCK)[0];
      if (!block || !plantCode) {
        return;
      }
      const category = block.getAttribute("data-mail-category");
      jQuery("#ecEditModal").data("source-block", block);
      jQuery
        .getJSON(dataApi(root, "detail"), {
          plant_code: plantCode,
          category: category,
        })
        .done(function (d) {
          jQuery("#ec-plant-code").val(d.plant_code);
          jQuery("#ec-category").val(d.category);
          jQuery("#ec-to").val(d.to_emails);
          jQuery("#ec-cc").val(d.cc_emails);
          jQuery("#ec-bcc").val(d.bcc_emails);
          jQuery("#ec-active").prop(
            "checked",
            d.is_active === undefined ? true : !!d.is_active
          );
          jQuery("#ecEditModalTitle").text(
            "Edit mail config — " + (d.plant_name || "") + " (" + (d.plant_code || "") + ")"
          );
          showModal();
        });
    });

    jQuery("#ecSaveBtn").on("click", function () {
      const block = jQuery("#ecEditModal").data("source-block");
      jQuery
        .ajax({
          url: dataApi(root, "save"),
          method: "POST",
          contentType: "application/json",
          data: JSON.stringify({
            plant_code: jQuery("#ec-plant-code").val(),
            category: jQuery("#ec-category").val(),
            to_emails: jQuery("#ec-to").val(),
            cc_emails: jQuery("#ec-cc").val(),
            bcc_emails: jQuery("#ec-bcc").val(),
            is_active: jQuery("#ec-active").is(":checked"),
          }),
          headers: { "X-CSRFToken": getCsrf() },
        })
        .done(function () {
          if (window.Swal) {
            Swal.fire({
              icon: "success",
              text: "Saved",
              timer: 1500,
              showConfirmButton: false,
            });
          }
          hideModal();
          if (block) {
            loadTableForBlock(root, block);
          } else {
            jQuery(BLOCK, root).each(function () {
              loadTableForBlock(root, this);
            });
          }
        })
        .fail(function (xhr) {
          const t = (xhr.responseJSON && xhr.responseJSON.error) || "Save failed";
          if (window.Swal) {
            Swal.fire({ icon: "error", text: t });
          } else {
            window.alert(t);
          }
        });
    });

    jQuery("#ecCancelBtn").on("click", function () {
      hideModal();
    });

    document.body.addEventListener("shown.bs.tab", function (e) {
      const b = e.target;
      if (!b || b.getAttribute("data-bs-toggle") !== "tab") {
        return;
      }
      const t = b.getAttribute("data-bs-target");
      if (!t) {
        return;
      }
      const pane = document.querySelector(t);
      if (!pane) {
        return;
      }
      var toLoad = [pane];
      if (pane.id === "email-report-pane") {
        const inner = pane.querySelector(".tab-pane.active");
        toLoad = inner ? [inner] : [];
      }
      jQuery(toLoad)
        .find(BLOCK)
        .each(function () {
          loadTableForBlock(root, this);
        });
    });

    jQuery("#email-tool-calib-pane " + BLOCK).each(function () {
      loadTableForBlock(root, this);
    });
  });
})();
