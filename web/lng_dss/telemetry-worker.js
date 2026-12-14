"use strict";

var COLORS = { teal: "#10b981", amber: "#d97706", gold: "#b49a5a" };

function toneFor(metricName) {
  var name = String(metricName || "").toLowerCase();
  if (name.indexOf("storage") >= 0 || name.indexOf("floating") >= 0) return "gold";
  if (name.indexOf("congestion") >= 0 || name.indexOf("curtail") >= 0 || name.indexOf("outage") >= 0 || name.indexOf("constraint") >= 0) return "amber";
  return "teal";
}

function paint(canvas, observations, width, height, items) {
  var context = canvas.getContext("2d");
  context.clearRect(0, 0, width, height);
  context.fillStyle = "#10161d";
  context.fillRect(0, 0, width, height);
  var variables = (items || []).slice(0, 49);
  if (!variables.length && !observations.length) return { metrics: 0, ticks: 0 };
  var times = [];
  variables.forEach(function (item) {
    var parsed = Date.parse(item.captured_at);
    if (isFinite(parsed)) times.push(parsed);
  });
  observations.forEach(function (row) {
    var parsed = Date.parse(row.available_at);
    if (isFinite(parsed)) times.push(parsed);
  });
  var minTime = times.length ? Math.min.apply(null, times) : Date.now();
  var maxTime = times.length ? Math.max.apply(null, times) : Date.now();
  var span = Math.max(1, maxTime - minTime);
  var rowHeight = Math.max(2, Math.floor((height - 28) / Math.max(1, variables.length)));
  variables.forEach(function (item, index) {
    var parsed = Date.parse(item.captured_at);
    var x = isFinite(parsed) ? Math.round(((parsed - minTime) / span) * (width - 4)) : width - 4;
    context.fillStyle = item.status === "MEASURED" ? COLORS.teal : COLORS.amber;
    context.fillRect(x, 4 + index * rowHeight, 2, 2);
  });
  var metricNames = [];
  var seen = {};
  observations.forEach(function (row) {
    var name = String(row.metric_name || "");
    if (name && !seen[name]) {
      seen[name] = true;
      metricNames.push(name);
    }
  });
  metricNames.sort();
  var bandTop = height - 20;
  var bandHeight = 14;
  context.fillStyle = "rgba(148, 163, 184, 0.16)";
  context.fillRect(0, bandTop - 1, width, 1);
  var ticks = variables.length;
  observations.forEach(function (row) {
    var parsed = Date.parse(row.available_at);
    var index = metricNames.indexOf(String(row.metric_name || ""));
    if (!isFinite(parsed) || index < 0) return;
    var x = Math.round(((parsed - minTime) / span) * (width - 4));
    var y = bandTop + Math.floor((index / Math.max(1, metricNames.length)) * bandHeight);
    context.fillStyle = COLORS[toneFor(row.metric_name)];
    context.fillRect(x, y, 2, 2);
    ticks += 1;
  });
  return {
    metrics: variables.length,
    ticks: ticks,
    observations: observations.length,
    measured: variables.filter(function (item) { return item.status === "MEASURED"; }).length
  };
}

var surface = null;

self.onmessage = function (event) {
  var message = event.data || {};
  if (message.canvas) surface = message.canvas;
  var result = paint(surface, message.observations || [], message.width || 1200, message.height || 180, message.items || []);
  self.postMessage({
    metrics: result.metrics,
    ticks: result.ticks,
    observations: result.observations,
    measured: result.measured,
    width: message.width || 1200,
    height: message.height || 180,
    rendered_at: new Date().toISOString()
  });
};
