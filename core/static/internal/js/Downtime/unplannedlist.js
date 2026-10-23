const _meta = document.getElementById("unplanned-list-meta").dataset;
const UNPLANNED_DATA_URL = _meta.urlFilter;

$(function () {
  function applyFilter() {
    $.post(
      UNPLANNED_DATA_URL,
      {
        start_date: $("#start_date").val(),
        end_date: $("#end_date").val(),
        machine_name: $("#machine_name").val(),
        csrfmiddlewaretoken: $("#csrfToken").val(),
      },
      function (res) {
        let body = $("#tableBody");
        body.empty();

        if (!res.downtime_list.length) {
          body.append(
            '<tr><td colspan="4" class="text-center">No data</td></tr>',
          );
          return;
        }

        res.downtime_list.forEach((d) => {
          let duration =
            d.total_minutes < 60
              ? d.total_minutes + " mins"
              : d.total_hours + " hrs";

          let reasons =
            '<div class="reason-cell">' +
            d.entries
              .map(
                (e) =>
                  `<span class="reason-badge">${e.short_text}: ${e.minutes} mins</span>`,
              )
              .join("") +
            "</div>";

          body.append(`
                    <tr>
                        <td class="text-center">${d.date}</td>
                        <td class="text-center">${d.process_name}</td>
                        <td class="text-center">${duration}</td>
                        <td>${reasons}</td>
                    </tr>
                `);
        });
      },
    );
  }

  $("#filterBtn").click(applyFilter);
  $("#resetFilter").click(() => location.reload());

  $("#generateExcel").click((e) => {
    e.preventDefault();
    XLSX.writeFile(
      XLSX.utils.table_to_book(document.getElementById("Unplanneddowntime"), {
        sheet: "Downtime Report",
      }),
      "Downtime_Report.xlsx",
    );
  });

  $("#generatePdf").click((e) => {
    e.preventDefault();
    PrismReportPdfTemplate.downloadHtmlReport(
      document.getElementById("report-section"),
      "Downtime_Report.pdf",
    ).catch((error) => {
      console.error("Downtime PDF export failed:", error);
      alert("Unable to create PDF. Please try again.");
    });
  });
});
