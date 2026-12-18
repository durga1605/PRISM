/** Legacy path shim → ToolCalibration/addtool_master.js */
(function () {
  var marker = "Tool_Fixture/add_tool.js";
  var scripts = document.getElementsByTagName("script");
  var base = "/static_files/internal/js/ToolCalibration/addtool_master.js?v=2";

  for (var i = scripts.length - 1; i >= 0; i--) {
    var src = scripts[i].getAttribute("src") || "";
    if (src.indexOf(marker) !== -1) {
      base = src.replace(/Tool_Fixture\/add_tool\.js(\?.*)?$/i, "ToolCalibration/addtool_master.js?v=2");
      break;
    }
  }

  var s = document.createElement("script");
  s.src = base;
  s.defer = true;
  document.head.appendChild(s);
})();
