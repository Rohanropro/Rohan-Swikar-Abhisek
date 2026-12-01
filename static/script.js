
"use strict";

// =====================================
// FLORA - MAIN JAVASCRIPT
// =====================================


const charts = {
    dashboard: null,
    production: null,
    crops: null,
    regional: null,
    dataCoverage: null,
    district: null,
    prediction: null ,
    climateRainfall: null,
climateTemperature: null,
    climateRegion: null,
    climateHumidityChart: null,
    climateSolarChart: null,
    district: null,
    province: null,
    environmentYield: null
};
let nepalMap = null;
let nepalDistrictLayer = null;
let nepalDistrictRows = new Map();
let nepalMetric = "production";
let nepalThresholds = [0, 0, 0, 0];
let analyticsFilters = null;
let mapRefreshSequence = 0;

// =====================================
// HELPER FUNCTIONS
// =====================================

function formatNumber(value) {
    return Number(value || 0).toLocaleString("en-US", {
        maximumFractionDigits: 2
    });
}


function setText(id, value) {
    const element = document.getElementById(id);

    if (element) {
        element.textContent = value;
    }
}


async function fetchJSON(url) {
    const response = await fetch(url);

    const result = await response.json();

    if (!response.ok || result.status !== "success") {
        throw new Error(result.message || "Request failed");
    }

    return result;
}

function fillSelect(id, rows, labelField, valueField, emptyLabel) {
    const select = document.getElementById(id);
    if (!select) return;
    select.replaceChildren(new Option(emptyLabel, ""));
    (rows || []).forEach(row => select.add(new Option(row[labelField], row[valueField])));
}

function fillDataList(id, rows, field) {
    const list = document.getElementById(id);
    if (!list) return;
    list.replaceChildren(...(rows || []).map(row => new Option(row[field], row[field])));
}

function replaceSelectOptions(select, rows, labelField, valueField, emptyLabel, selectedValue) {
    if (!select) return;
    select.replaceChildren(new Option(emptyLabel, ""));
    (rows || []).forEach(row => select.add(new Option(row[labelField], row[valueField])));
    select.value = (rows || []).some(row => String(row[valueField]) === String(selectedValue)) ? String(selectedValue) : "";
}

function refreshLocationFilterGroup(group) {
    if (!analyticsFilters) return;
    const regionSelect = document.getElementById(group.region);
    const provinceSelect = document.getElementById(group.province);
    const districtSelect = document.getElementById(group.district);
    if (!provinceSelect || !districtSelect) return;

    const regionId = regionSelect?.value || "";
    const selectedProvince = provinceSelect.value;
    const selectedDistrict = districtSelect.value;
    const allowedProvinces = analyticsFilters.provinces.filter(province =>
        !regionId || analyticsFilters.districts.some(district =>
            String(district.province_id) === String(province.province_id) &&
            String(district.region_id) === String(regionId)
        )
    );
    replaceSelectOptions(provinceSelect, allowedProvinces, "province_name", "province_id", "All Provinces", selectedProvince);

    const provinceId = provinceSelect.value;
    const allowedDistricts = analyticsFilters.districts.filter(district =>
        (!regionId || String(district.region_id) === String(regionId)) &&
        (!provinceId || String(district.province_id) === String(provinceId))
    );
    replaceSelectOptions(districtSelect, allowedDistricts, "district_name", "district_id", "All Districts", selectedDistrict);
}

function setupLocationFilterGroups(groups) {
    groups.forEach(group => {
        const regionSelect = document.getElementById(group.region);
        const provinceSelect = document.getElementById(group.province);
        const districtSelect = document.getElementById(group.district);
        if (!provinceSelect || !districtSelect) return;
        const refresh = () => refreshLocationFilterGroup(group);
        [regionSelect, provinceSelect].filter(Boolean).forEach(select => {
            if (select.dataset.locationCascadeBound === "true") return;
            select.addEventListener("change", refresh);
            select.dataset.locationCascadeBound = "true";
        });
        refresh();
    });
}

function bindYearSearch(inputId, targetIds, triggerId, statusId) {
    const input = document.getElementById(inputId);
    if (!input) return;
    const applyYear = () => {
        const term = input.value.trim().toLowerCase();
        if (!term) return;
        const years = analyticsFilters?.years || [];
        const exact = years.find(row => String(row.production_year).toLowerCase() === term);
        const matches = exact ? [exact] : years.filter(row => String(row.production_year).toLowerCase().startsWith(term));
        const status = document.getElementById(statusId);
        if (matches.length !== 1) {
            if (status) status.textContent = matches.length ? "Choose a full year from the suggestions." : "Choose a year from the listed annual records.";
            return;
        }
        const year = String(matches[0].production_year);
        targetIds.forEach(id => {
            const select = document.getElementById(id);
            if (select && [...select.options].some(option => option.value === year)) select.value = year;
        });
        input.value = "";
        if (status) status.textContent = `Showing ${year} BS records.`;
        document.getElementById(triggerId)?.dispatchEvent(new Event("change", { bubbles: true }));
    };
    input.addEventListener("change", applyYear);
    input.addEventListener("keydown", event => {
        if (event.key === "Enter") {
            event.preventDefault();
            applyYear();
        }
    });
}


function showChartError(canvasId, message) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return;
    const container = canvas.parentElement;
    if (!container) return;
    let notice = container.querySelector(`[data-chart-error="${canvasId}"]`);
    if (!notice) {
        notice = document.createElement("p");
        notice.dataset.chartError = canvasId;
        notice.className = "chart-error";
        container.appendChild(notice);
    }
    notice.textContent = message;
    canvas.style.display = "none";
}


function showTableMessage(message) {
    const body = document.getElementById("regionalTableBody");

    if (!body) return;

    body.replaceChildren();

    const row = document.createElement("tr");
    const cell = document.createElement("td");

    cell.colSpan = 6;
    cell.textContent = message;

    row.appendChild(cell);
    body.appendChild(row);
}


function createChart(canvasId, config) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return null;
    const heading = canvas.closest(".chart-card")?.querySelector("h2")?.textContent?.trim();
    const viewDescription = canvas.closest(".chart-card")?.querySelector(".chart-view-control select")?.selectedOptions?.[0]?.textContent?.trim();
    canvas.setAttribute("role", "img");
    canvas.setAttribute("aria-label", `${heading || "Agriculture data"} chart${viewDescription ? `. ${viewDescription}.` : "."}`);
    const container = canvas.parentElement;
    const notice = container?.querySelector(`[data-chart-error="${canvasId}"]`);
    notice?.remove();
    canvas.style.display = "block";
    if (typeof Chart === "undefined") {
        showChartError(canvasId, "Chart library could not load. Check your internet connection.");
        return null;
    }
    return new Chart(canvas, config);
}

function chartViewMode(controlId) {
    return document.getElementById(controlId)?.value === "indexed" ? "indexed" : "actual";
}

function chartSeriesValues(values, mode) {
    const numeric = values.map(value => value == null || !Number.isFinite(Number(value)) ? null : Number(value));
    if (mode !== "indexed") return numeric;
    const baseline = numeric.find(value => value != null && value > 0);
    if (baseline == null) return numeric;
    return numeric.map(value => value == null ? null : value / baseline * 100);
}

function chartSeriesLabel(label, mode) {
    return mode === "indexed" ? `${label.replace(/\s*\([^)]*\)/g, "")} index` : label;
}

function chartAxisLabel(label, mode) {
    return mode === "indexed" ? "Index (first non-zero year = 100)" : label;
}


// =====================================
// DASHBOARD SUMMARY
// =====================================

async function loadSummary() {
    try {
        const result = await fetchJSON("/api/dashboard/summary");

        const data = result.data;

        setText("totalProduction", formatNumber(data.total_production));
        setText("totalArea", formatNumber(data.total_area));
        setText("totalCrops", formatNumber(data.total_crops));
        setText("totalDistricts", formatNumber(data.total_districts));

        console.log("Dashboard summary loaded.");

    } catch (error) {
        console.error("Summary error:", error);

        [
            "totalProduction",
            "totalArea",
            "totalCrops",
            "totalDistricts"
        ].forEach(id => setText(id, "Unavailable"));
    }
}

async function loadDashboardAnalysis() {
    const params = new URLSearchParams();
    [["dashboardCropFilter", "crop_id"], ["dashboardYearFilter", "year"], ["dashboardRegionFilter", "region_id"], ["dashboardProvinceFilter", "province_id"], ["dashboardDistrictFilter", "district_id"]]
        .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
    const query = params.toString();
    try {
        const [summary, trend, recent] = await Promise.all([
            fetchJSON(`/api/dashboard/filtered-summary?${query}`),
            fetchJSON(`/api/dashboard/filtered-trend?${query}`),
            fetchJSON("/api/dashboard/recent"),
        ]);
        const data = summary.data;
        setText("totalProduction", formatNumber(data.total_production));
        setText("totalArea", formatNumber(data.total_area));
        setText("totalCrops", formatNumber(data.total_crops));
        setText("totalDistricts", formatNumber(data.total_districts));
        if (charts.dashboard) charts.dashboard.destroy();
        if (!trend.data.length) showChartError("dashboardTrendChart", "No annual records match these filters.");
        else {
            const mode = chartViewMode("dashboardTrendScale");
            charts.dashboard = createChart("dashboardTrendChart", {
            type: "line",
            data: { labels: trend.data.map(item => item.production_year), datasets: [{
                label: chartSeriesLabel("Production (tonnes)", mode), data: chartSeriesValues(trend.data.map(item => Number(item.total_production || 0)), mode),
                borderColor: "#23834e", backgroundColor: "rgba(35,131,78,0.12)", fill: true, tension: 0.3, borderWidth: 3,
            }] },
            options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true, title: { display: true, text: chartAxisLabel("Production (tonnes)", mode) } } } },
        });
        }
        const body = document.getElementById("recentRecordsBody");
        body.replaceChildren();
        recent.data.forEach(record => {
            const row = document.createElement("tr");
            [record.agricultural_year, record.crop_name, record.district_name, formatNumber(record.area_ha), formatNumber(record.production_mt), formatNumber(record.yield_kg_ha)].forEach(value => {
                const cell = document.createElement("td"); cell.textContent = value ?? "—"; row.appendChild(cell);
            });
            body.appendChild(row);
        });
    } catch (error) {
        console.error("Dashboard data error:", error);
        showChartError("dashboardTrendChart", "Unable to load dashboard data.");
    }
}

async function loadProvinceAnalysis(filters = new URLSearchParams(), requestSequence = null) {
    try {
        const result = await fetchJSON(`/api/provinces/summary?${filters.toString()}`);
        if (requestSequence !== null && requestSequence !== mapRefreshSequence) return;
        const rows = result.data;
        const body = document.getElementById("provinceTableBody");
        body.replaceChildren();
        rows.forEach(province => {
            const row = document.createElement("tr");
            [province.province_name, formatNumber(province.total_districts), formatNumber(province.total_crops), formatNumber(province.total_production), formatNumber(province.total_area), formatNumber(province.weighted_yield)].forEach(value => {
                const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell);
            });
            body.appendChild(row);
        });
        if (!rows.length) {
            const row = document.createElement("tr"), cell = document.createElement("td");
            cell.colSpan = 6; cell.textContent = "No province results match these filters."; row.appendChild(cell); body.appendChild(row);
        }
        if (charts.province) charts.province.destroy();
        if (!rows.length) {
            showChartError("provinceChart", "No province results match these filters.");
            return;
        }
        charts.province = createChart("provinceChart", {
            type: "bar", data: { labels: rows.map(row => row.province_name), datasets: [{
                label: "Production (tonnes)", data: rows.map(row => Number(row.total_production || 0)),
                backgroundColor: ["#216743", "#398b5d", "#57a879", "#78bd92", "#a0cfae", "#62836c", "#286146"], borderRadius: 7,
            }] }, options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true } } },
        });
    } catch (error) {
        if (requestSequence !== null && requestSequence !== mapRefreshSequence) return;
        console.error("Province analysis error:", error); showChartError("provinceChart", "Unable to load province data.");
    }
}

function normalizeGeoDistrict(value) {
    const raw = String(value || "").trim().toUpperCase();
    const aliases = {
        CHITAWAN: "Chitwan",
        KABHREPALANCHOK: "Kavrepalanchok",
        KAPILBASTU: "Kapilvastu",
        MAKAWANPUR: "Makwanpur",
        NAWALPARASI_E: "Nawalpur",
        NAWALPARASI_W: "Parasi",
        RUKUM_E: "Rukum East",
        RUKUM_W: "Rukum West",
    };
    return aliases[raw] || raw.replace(/_/g, " ").toLowerCase().replace(/\b\w/g, letter => letter.toUpperCase());
}

function districtKey(value) {
    return normalizeGeoDistrict(value).toLocaleLowerCase().replace(/\s+/g, " ");
}

function mapDistrictValue(row) {
    if (!row) return null;
    const value = nepalMetric === "yield" ? row.weighted_yield : row.total_production;
    return value == null ? null : Number(value);
}

function mapColor(value, thresholds) {
    if (value == null || !Number.isFinite(value)) return "#e9eeea";
    const colors = ["#e6f3e8", "#bfe2c6", "#83c394", "#4a9a68", "#236344"];
    if (value <= thresholds[0]) return colors[0];
    if (value <= thresholds[1]) return colors[1];
    if (value <= thresholds[2]) return colors[2];
    if (value <= thresholds[3]) return colors[3];
    return colors[4];
}

function currentMapFilters() {
    const params = new URLSearchParams();
    [["mapCropFilter", "crop_id"], ["mapYearFilter", "year"], ["mapRegionFilter", "region_id"], ["mapProvinceFilter", "province_id"], ["mapDistrictFilter", "district_id"]]
        .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
    return params;
}

function updateMapResultsTable(rows) {
    const body = document.getElementById("mapResultsBody");
    if (!body) return;
    body.replaceChildren();
    if (!rows.length) {
        const row = document.createElement("tr"), cell = document.createElement("td");
        cell.colSpan = 7;
        cell.textContent = "No district results match these filters.";
        row.appendChild(cell); body.appendChild(row);
        return;
    }
    rows.forEach(item => {
        const row = document.createElement("tr");
        [item.district_name, item.province_name, item.region_name, formatNumber(item.total_crops), formatNumber(item.total_production), formatNumber(item.total_area), formatNumber(item.weighted_yield)]
            .forEach(value => { const cell = document.createElement("td"); cell.textContent = value ?? "—"; row.appendChild(cell); });
        body.appendChild(row);
    });
}

function updateMapLegend(values) {
    const legend = document.getElementById("mapLegend");
    if (!legend) return;
    legend.replaceChildren();
    const finite = values.filter(Number.isFinite).sort((a, b) => a - b);
    const title = document.createElement("strong");
    title.textContent = nepalMetric === "yield" ? "Yield (kg/ha)" : "Production (tonnes)";
    const gradient = document.createElement("span"); gradient.className = "map-legend-gradient";
    const labels = document.createElement("div"); labels.className = "map-legend-labels";
    const low = document.createElement("span"); low.textContent = finite.length ? formatNumber(finite[0]) : "No matching values";
    const high = document.createElement("span"); high.textContent = finite.length ? formatNumber(finite[finite.length - 1]) : "";
    labels.append(low, high); legend.append(title, gradient, labels);
}

function showMapDistrict(featureLayer) {
    const featureName = normalizeGeoDistrict(featureLayer.feature?.properties?.DISTRICT);
    const row = nepalDistrictRows.get(districtKey(featureName));
    const box = document.createElement("div");
    const heading = document.createElement("strong"); heading.textContent = featureName; box.appendChild(heading);
    const values = row ? [
        [`${nepalMetric === "yield" ? "Yield" : "Production"}`, nepalMetric === "yield" ? `${formatNumber(row.weighted_yield)} kg/ha` : `${formatNumber(row.total_production)} tonnes`],
        ["Cultivated area", `${formatNumber(row.total_area)} ha`],
        ["Province", row.province_name || "—"],
        ["Ecological region", row.region_name || "—"],
    ] : [["Data", "No production record matches the current filters."]];
    values.forEach(([label, value]) => {
        const line = document.createElement("div"); line.textContent = `${label}: ${value}`; box.appendChild(line);
    });
    if (row?.district_id) {
        const link = document.createElement("a"); link.href = `/districts?district_id=${row.district_id}`;
        link.textContent = "Open district records"; link.className = "map-popup-link"; box.appendChild(link);
    }
    featureLayer.bindPopup(box, { maxWidth: 260 }).openPopup();
}

async function updateNepalMap() {
    const requestSequence = ++mapRefreshSequence;
    const params = currentMapFilters();
    const metricSelect = document.getElementById("mapMetricFilter");
    nepalMetric = metricSelect?.value || "production";
    try {
        const query = params.toString();
        const [result] = await Promise.all([
            fetchJSON(`/api/districts/analysis?${query}`),
            loadRegionalAnalysis(params, requestSequence),
            loadProvinceAnalysis(params, requestSequence),
        ]);
        if (requestSequence !== mapRefreshSequence) return;
        updateMapResultsTable(result.data);
        nepalDistrictRows = new Map(result.data.map(row => [districtKey(row.district_name), row]));
        if (!nepalMap || !nepalDistrictLayer) return;
        const locationScoped = ["region_id", "province_id", "district_id"].some(key => params.has(key));
        const values = result.data.map(mapDistrictValue).filter(value => value != null && Number.isFinite(value)).sort((a, b) => a - b);
        const quantile = fraction => values.length ? values[Math.min(values.length - 1, Math.floor((values.length - 1) * fraction))] : 0;
        nepalThresholds = [0.2, 0.4, 0.6, 0.8].map(quantile);
        nepalDistrictLayer.setStyle(feature => {
            const row = nepalDistrictRows.get(districtKey(feature.properties?.DISTRICT));
            const hidden = locationScoped && !row;
            return { color: hidden ? "transparent" : "#ffffff", weight: hidden ? 0 : 1, opacity: 1, fillColor: mapColor(mapDistrictValue(row), nepalThresholds), fillOpacity: hidden ? 0 : 0.9 };
        });
        updateMapLegend(values);
        document.getElementById("mapMessage").textContent = locationScoped
            ? `${result.data.length} districts shown for the selected location and production filters.`
            : `${result.data.length} districts shown. Gray districts have no matching production values.`;
        nepalDistrictLayer.eachLayer(layer => {
            const element = layer.getElement();
            if (!element) return;
            const featureName = normalizeGeoDistrict(layer.feature?.properties?.DISTRICT);
            const row = nepalDistrictRows.get(districtKey(featureName));
            const value = mapDistrictValue(row);
            const description = row
                ? `${featureName}, ${row.province_name || "Nepal"}: ${nepalMetric === "yield" ? `${formatNumber(value)} kilograms per hectare` : `${formatNumber(value)} tonnes production`}. Select for details.`
                : `${featureName}: no matching production data. Select for details.`;
            element.setAttribute("role", "button");
            element.setAttribute("tabindex", "0");
            element.setAttribute("aria-label", description);
            if (!element.dataset.keyboardReady) {
                element.addEventListener("keydown", event => {
                    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); showMapDistrict(layer); }
                });
                element.dataset.keyboardReady = "true";
            }
        });
    } catch (error) {
        if (requestSequence !== mapRefreshSequence) return;
        console.error("Nepal map data error:", error);
        updateMapResultsTable([]);
        document.getElementById("mapMessage").textContent = "Unable to load map values. The district results table remains available.";
    }
}

async function initializeNepalMap() {
    const container = document.getElementById("nepalMap");
    if (!container) return;
    if (!window.L) {
        document.getElementById("mapMessage").textContent = "The map library could not load. Check your internet connection.";
        await updateNepalMap();
        return;
    }
    try {
        const response = await fetch("/static/data/nepal_districts.geojson");
        if (!response.ok) throw new Error("District boundary file was unavailable.");
        const boundaries = await response.json();
        nepalMap = L.map(container, { zoomControl: true, scrollWheelZoom: false, keyboard: true });
        nepalDistrictLayer = L.geoJSON(boundaries, {
            style: feature => {
                const row = nepalDistrictRows.get(districtKey(feature.properties?.DISTRICT));
                return { color: "#ffffff", weight: 1, fillColor: mapColor(mapDistrictValue(row), nepalThresholds), fillOpacity: 0.9 };
            },
            onEachFeature: (feature, layer) => {
                layer.on({
                    mouseover: event => event.target.setStyle({ weight: 2.2, color: "#153e2c", fillOpacity: 1 }),
                    mouseout: event => nepalDistrictLayer.resetStyle(event.target),
                    click: event => showMapDistrict(event.target),
                });
            },
        }).addTo(nepalMap);
        nepalMap.fitBounds(nepalDistrictLayer.getBounds(), { padding: [12, 12] });
        await updateNepalMap();
        setTimeout(() => nepalMap?.invalidateSize(), 50);
    } catch (error) {
        console.error("Nepal map could not load:", error);
        document.getElementById("mapMessage").textContent = "The district map could not load. Open the district results table below instead.";
        await updateNepalMap();
    }
}


// =====================================
// LOAD FILTER OPTIONS
// =====================================

async function loadFilters() {
    const result = await fetchJSON("/api/dashboard/filters");
    analyticsFilters = result;
    ["cropFilter", "dashboardCropFilter", "environmentCrop", "mapCropFilter"].forEach(id =>
        fillSelect(id, result.crops, "crop_name", "crop_id", "All Crops"));
    ["yearFilter", "dashboardYearFilter", "environmentYear", "mapYearFilter"].forEach(id =>
        fillSelect(id, result.years, "production_year", "production_year", "All Years"));
    fillSelect("trendStartYear", result.years, "production_year", "production_year", "First year");
    fillSelect("trendEndYear", result.years, "production_year", "production_year", "Latest year");
    fillDataList("trendYearOptions", result.years, "production_year");
    fillDataList("climateMatchYearOptions", result.years, "production_year");
    ["regionFilter", "trendRegionFilter", "dashboardRegionFilter", "environmentRegion", "mapRegionFilter"].forEach(id =>
        fillSelect(id, result.regions, "region_name", "region_id", "All Ecological Regions"));
    ["provinceFilter", "trendProvinceFilter", "dashboardProvinceFilter", "environmentProvince", "mapProvinceFilter"].forEach(id =>
        fillSelect(id, result.provinces, "province_name", "province_id", "All Provinces"));
    ["comparisonDistrictFilter", "trendDistrictFilter", "dashboardDistrictFilter", "environmentDistrict", "mapDistrictFilter"].forEach(id =>
        fillSelect(id, result.districts, "district_name", "district_id", "All Districts"));
    setupLocationFilterGroups([
        { region: "dashboardRegionFilter", province: "dashboardProvinceFilter", district: "dashboardDistrictFilter" },
        { region: "trendRegionFilter", province: "trendProvinceFilter", district: "trendDistrictFilter" },
        { region: "regionFilter", province: "provinceFilter", district: "comparisonDistrictFilter" },
        { region: "environmentRegion", province: "environmentProvince", district: "environmentDistrict" },
        { region: "mapRegionFilter", province: "mapProvinceFilter", district: "mapDistrictFilter" },
    ]);
}


// =====================================
// PRODUCTION TREND CHART
// =====================================

async function loadProductionChart() {
    const canvas = document.getElementById("productionChart");

    if (!canvas) return;

    try {
        const params = new URLSearchParams();
        [["cropFilter", "crop_id"], ["trendRegionFilter", "region_id"], ["trendProvinceFilter", "province_id"], ["trendDistrictFilter", "district_id"], ["trendStartYear", "year_from"], ["trendEndYear", "year_to"]]
            .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
        const url = `/api/dashboard/filtered-trend?${params.toString()}`;

        const result = await fetchJSON(url);

        if (charts.production) {
            charts.production.destroy();
            charts.production = null;
        }

        if (!result.data.length) {
            showChartError("productionChart", "No production records found.");
            return;
        }

        const selectedView = document.getElementById("trendScale")?.value || "actual";
        const mode = selectedView === "indexed" ? "indexed" : "actual";
        const focusedRange = selectedView === "focused";
        setText("trendFilterMessage", focusedRange
            ? "Fluctuation view zooms the production axis from 16,000,000 to 17,000,000 tonnes in 100,000-tonne intervals. Values outside the zoom are clipped; choose Full range to see all values."
            : mode === "indexed"
                ? "Relative index makes year-to-year movement easier to compare when crop totals differ widely. Each line starts at 100."
                : "Actual values show the recorded tonnes and yield in their original units.");
        charts.production = createChart("productionChart", {
            type: "line",

            data: {
                labels: result.data.map(item => item.production_year),

                datasets: [{
                    label: chartSeriesLabel("Production (tonnes)", mode),

                    data: chartSeriesValues(result.data.map(
                        item => Number(item.total_production || 0)
                    ), mode),

                    borderColor: "#23834e",
                    backgroundColor: "rgba(35,131,78,0.12)",
                    fill: true,
                    tension: 0.35,
                    borderWidth: 3,
                    pointRadius: 4,
                    yAxisID: "y"
                }, {
                    label: chartSeriesLabel("Yield (kg/ha)", mode),
                    data: chartSeriesValues(result.data.map(item => item.weighted_yield == null ? null : Number(item.weighted_yield)), mode),
                    borderColor: "#e58b45",
                    backgroundColor: "rgba(229,139,69,0.08)",
                    tension: 0.35,
                    borderWidth: 2,
                    pointRadius: 3,
                    yAxisID: mode === "indexed" ? "y" : "y1"
                }]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                plugins: {
                    legend: {
                        display: true
                    }
                },

                scales: {
                    y: {
                        beginAtZero: !focusedRange,
                        ...(focusedRange ? {
                            min: 16000000,
                            max: 17000000,
                            ticks: { stepSize: 100000, callback: value => Number(value).toLocaleString("en-US") },
                        } : {}),
                        title: { display: true, text: focusedRange ? "Production (tonnes) · zoomed 16,000,000–17,000,000 · 100,000 intervals" : chartAxisLabel("Production (tonnes)", mode) }
                    },
                    y1: {
                        type: "linear", position: "right", beginAtZero: true, display: mode !== "indexed",
                        grid: { drawOnChartArea: false },
                        title: { display: true, text: chartAxisLabel("Yield (kg/ha)", mode) }
                    }
                }
            }
        });

    } catch (error) {
        console.error("Production chart error:", error);
        showChartError("productionChart", "Unable to load production trends.");
    }
}


// =====================================
// CROP COMPARISON CHART
// =====================================

async function loadCropChart() {
    const canvas = document.getElementById("cropChart");

    if (!canvas) return;

    try {
        const params = new URLSearchParams();
        [["yearFilter", "year"], ["regionFilter", "region_id"], ["provinceFilter", "province_id"], ["comparisonDistrictFilter", "district_id"]]
            .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
        const cropSearch = document.getElementById("comparisonCropSearch")?.value.trim();
        if (cropSearch) params.set("crop_search", cropSearch);
        const filteredUrl = `/api/dashboard/filtered-crops?${params.toString()}`;

        const result = await fetchJSON(filteredUrl);

        if (charts.crops) {
            charts.crops.destroy();
            charts.crops = null;
        }

        if (!result.data.length) {
            showChartError("cropChart", "No crop production records found.");
            setText("comparisonSearchMessage", "No crop records match the current search and filters.");
            const emptyTable = document.getElementById("comparisonTableBody");
            if (emptyTable) emptyTable.innerHTML = '<tr><td colspan="4">No matching crop records.</td></tr>';
            return;
        }

        const metric = document.getElementById("comparisonMetric")?.value || "production";
        const metricLabel = metric === "yield" ? "Yield (kg/ha)" : "Production (tonnes)";
        const scale = document.getElementById("comparisonScale")?.value || "linear";
        const chartRows = scale === "logarithmic"
            ? result.data.filter(item => Number(metric === "yield" ? item.weighted_yield : item.total_production) > 0)
            : result.data;
        if (!chartRows.length) showChartError("cropChart", "No positive values are available for a logarithmic chart. The results table still shows the matching rows.");
        setText("comparisonSearchMessage", `${cropSearch ? `Showing crops matching “${cropSearch}”. ` : `Showing ${result.data.length} crop varieties. `}${scale === "logarithmic" ? "Log scale omits zero bars from the chart; exact values remain in the table." : "Choose logarithmic scale to inspect smaller totals alongside larger crops."}`);
        const metricValues = chartRows.map(item => Number(metric === "yield" ? item.weighted_yield : item.total_production));

        if (chartRows.length) charts.crops = createChart("cropChart", {
            type: "bar",

            data: {
                labels: chartRows.map(item => item.crop_name),

                datasets: [{
                    label: metricLabel,
                    data: metricValues,

                    backgroundColor: chartRows.map((_, index) => [
                        "#256b45",
                        "#398b5d",
                        "#57a879",
                        "#78bd92",
                        "#a0d0ae",
                        "#4b8261",
                        "#89a994",
                        "#315c43",
                        "#b1c9b6"
                    ][index % 9]),

                    borderRadius: 6
                }]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                plugins: {
                    legend: {
                        display: false
                    }
                },

                scales: {
                    y: {
                        type: scale === "logarithmic" ? "logarithmic" : "linear",
                        beginAtZero: scale !== "logarithmic",
                        title: { display: true, text: metricLabel }
                    }
                }
            }
        });

        const table = document.getElementById("comparisonTableBody");
        if (table) {
            table.replaceChildren();
            result.data.forEach(item => {
                const row = document.createElement("tr");
                [item.crop_name, formatNumber(item.total_production), formatNumber(item.total_area), item.weighted_yield == null ? "—" : formatNumber(item.weighted_yield)].forEach(value => {
                    const cell = document.createElement("td"); cell.textContent = value; row.appendChild(cell);
                });
                table.appendChild(row);
            });
        }

    } catch (error) {
        console.error("Crop chart error:", error);
        showChartError("cropChart", "Unable to load crop comparison.");
    }
}


// =====================================
// REGIONAL ANALYSIS
// =====================================

async function loadRegionalAnalysis(filters = new URLSearchParams(), requestSequence = null) {
    try {
        const result = await fetchJSON(`/api/regional/summary?${filters.toString()}`);
        if (requestSequence !== null && requestSequence !== mapRefreshSequence) return;

        const regions = result.data;

        // Calculate regional totals

        const totalProduction = regions.reduce(
            (sum, region) =>
                sum + Number(region.total_production || 0),
            0
        );

        const totalArea = regions.reduce(
            (sum, region) =>
                sum + Number(region.total_area || 0),
            0
        );

        const totalDistricts = regions.reduce(
            (sum, region) =>
                sum + Number(region.total_districts || 0),
            0
        );

        // Update summary cards

        setText("regionalProduction", formatNumber(totalProduction));
        setText("regionalArea", formatNumber(totalArea));
        setText("regionalCount", regions.length);
        setText("regionalDistricts", totalDistricts);

        // Update regional table

        const tableBody = document.getElementById("regionalTableBody");

        if (tableBody) {
            tableBody.replaceChildren();

            regions.forEach(region => {
                const row = document.createElement("tr");

                const values = [
                    region.region_name,
                    formatNumber(region.total_districts),
                    formatNumber(region.total_crops),
                    formatNumber(region.total_production),
                    formatNumber(region.total_area),
                    formatNumber(region.weighted_yield)
                ];

                values.forEach(value => {
                    const cell = document.createElement("td");
                    cell.textContent = value;
                    row.appendChild(cell);
                });

                tableBody.appendChild(row);
            });
            if (!regions.length) {
                const row = document.createElement("tr"), cell = document.createElement("td");
                cell.colSpan = 6; cell.textContent = "No regional results match these filters.";
                row.appendChild(cell); tableBody.appendChild(row);
            }
        }

        // Update regional chart

        const canvas = document.getElementById("regionalChart");

        if (canvas) {
            if (charts.regional) {
                charts.regional.destroy();
                charts.regional = null;
            }

            if (!regions.length) {
                showChartError("regionalChart", "No regional results match these filters.");
                return;
            }

            charts.regional = createChart("regionalChart", {
                type: "bar",

                data: {
                    labels: regions.map(
                        region => region.region_name
                    ),

                    datasets: [{
                        label: "Production (Tonnes)",

                        data: regions.map(
                            region => Number(region.total_production || 0)
                        ),

                        backgroundColor: [
                            "#398b5d",
                            "#57a879",
                            "#78bd92"
                        ],

                        borderRadius: 8
                    }]
                },

                options: {
                    responsive: true,
                    maintainAspectRatio: false,

                    plugins: {
                        legend: {
                            display: false
                        }
                    },

                    scales: {
                        y: {
                            beginAtZero: true,

                            title: {
                                display: true,
                                text: "Production (Tonnes)"
                            }
                        }
                    }
                }
            });
        }

        console.log("Regional analysis loaded.");

    } catch (error) {
        if (requestSequence !== null && requestSequence !== mapRefreshSequence) return;
        console.error("Regional analysis error:", error);

        setText("regionalProduction", "Unavailable");
        setText("regionalArea", "Unavailable");
        setText("regionalCount", "Unavailable");
        setText("regionalDistricts", "Unavailable");

        showTableMessage("Unable to load regional data.");
        showChartError("regionalChart", "Unable to load regional chart.");
    }
}

/* =====================================
   DISTRICT ANALYSIS
===================================== */





// =====================================
// YIELD PREDICTION
// =====================================

async function loadPredictionFilters() {
    const result = await fetchJSON("/api/prediction/filters");
    const cropSelect = document.getElementById("predictionCrop");
    cropSelect.replaceChildren(
        new Option("Select Crop", "")
    );

    result.crops.forEach(crop => {
        cropSelect.add(
            new Option(crop.crop_name, crop.crop_id)
        );
    });

    fillSelect("predictionRegion", result.regions, "region_name", "region_id", "All Ecological Regions");
    fillSelect("predictionProvince", result.provinces, "province_name", "province_id", "All Provinces");
    fillSelect("predictionDistrict", result.districts, "district_name", "district_id", "All Districts");
}


async function loadYieldPrediction() {
    const cropSelect = document.getElementById("predictionCrop");
    const regionSelect = document.getElementById("predictionRegion");

    const cropId = cropSelect.value;
    const regionId = regionSelect.value;

    if (!cropId) {
        setText("predictionMessage", "Please select a crop first.");
        return;
    }

    setText("predictionMessage", "Calculating prediction...");
    setText("predictedYield", "--");
    setText("predictedYear", "Next year");
    setText("latestYield", "--");
    setText("yieldChange", "--");
    setText("yieldTrend", "--");

    const params = new URLSearchParams({
        crop_id: cropId
    });

    if (regionId) {
        params.append("region_id", regionId);
    }
    const provinceId = document.getElementById("predictionProvince")?.value;
    const districtId = document.getElementById("predictionDistrict")?.value;
    const expectedRainfall = document.getElementById("expectedRainfall")?.value;
    const expectedTemperature = document.getElementById("expectedTemperature")?.value;
    if (provinceId) params.append("province_id", provinceId);
    if (districtId) params.append("district_id", districtId);
    if (expectedRainfall !== "") params.append("expected_rainfall", expectedRainfall);
    if (expectedTemperature !== "") params.append("expected_temperature", expectedTemperature);

    try {
        const result = await fetchJSON(
            `/api/prediction/yield?${params.toString()}`
        );

        const history = result.data || [];
        const prediction = result.prediction;

        if (charts.prediction) {
            charts.prediction.destroy();
            charts.prediction = null;
        }

        if (!history.length) {
            setText("predictionMessage", "No valid historical records found.");
            return;
        }

        if (!prediction) {
            setText(
                "predictionMessage",
                result.message || "At least two years of records are required."
            );
            return;
        }

        setText(
            "predictedYield",
            formatNumber(prediction.yield)
        );

        setText(
            "predictedYear",
            `Year ${prediction.year} · Kg/hectare`
        );

        setText(
            "latestYield",
            formatNumber(prediction.latest_yield)
        );

        setText(
            "yieldChange",
            prediction.change_percent === null
                ? "Unavailable"
                : `${prediction.change_percent > 0 ? "+" : ""}${prediction.change_percent}%`
        );

        setText("yieldTrend", prediction.trend);

        setText(
            "predictionMessage",
            result.message || "Estimate based on matched annual production and climate records. Actual future yields may differ."
        );

        const labels = history.map(item => item.year);
        labels.push(prediction.year);

        const historicalValues = history.map(item => item.yield);
        historicalValues.push(null);

        const predictionValues = history.map(() => null);
        predictionValues[predictionValues.length - 1] =
            prediction.latest_yield;
        predictionValues.push(prediction.yield);

        charts.prediction = createChart("predictionChart", {
            type: "line",

            data: {
                labels: labels,

                datasets: [
                    {
                        label: "Recorded Yield",
                        data: historicalValues,
                        borderColor: "#23834e",
                        backgroundColor: "rgba(35,131,78,0.12)",
                        borderWidth: 3,
                        tension: 0.3,
                        fill: true,
                        spanGaps: false
                    },
                    {
                        label: "Predicted Yield",
                        data: predictionValues,
                        borderColor: "#e39b32",
                        backgroundColor: "rgba(227,155,50,0.12)",
                        borderWidth: 3,
                        borderDash: [7, 5],
                        pointRadius: 5,
                        tension: 0.2,
                        fill: false,
                        spanGaps: false
                    }
                ]
            },

            options: {
                responsive: true,
                maintainAspectRatio: false,

                plugins: {
                    legend: {
                        display: true
                    }
                },

                scales: {
                    y: {
                        beginAtZero: true,
                        title: {
                            display: true,
                            text: "Yield (Kg per hectare)"
                        }
                    },

                    x: {
                        title: {
                            display: true,
                            text: "Production Year"
                        }
                    }
                }
            }
        });

    } catch (error) {
        console.error("Yield prediction error:", error);

        setText(
            "predictionMessage",
            error.message || "Unable to generate prediction."
        );
    }
}
// =====================================
// CLIMATE ANALYSIS
// =====================================

async function loadEnvironmentYield() {
    const body = document.getElementById("environmentYieldBody");
    const params = new URLSearchParams();
    [["environmentCrop", "crop_id"], ["environmentYear", "year"], ["environmentRegion", "region_id"], ["environmentProvince", "province_id"], ["environmentDistrict", "district_id"]]
        .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
    try {
        const result = await fetchJSON(`/api/environment-yield?${params.toString()}`);
        const rows = result.data || [];
        const selectedYear = document.getElementById("environmentYear")?.value;
        setText("climateMatchCoverage", rows.length
            ? `${rows.length} matched BS year${rows.length === 1 ? "" : "s"}${selectedYear ? ` · ${selectedYear}` : ` · ${rows[0].year}–${rows[rows.length - 1].year}`}. Matched annual production and climate observations are shown below.`
            : "No matching annual production and climate records for these filters. Only years present in both datasets can be compared.");
        if (charts.environmentYield) charts.environmentYield.destroy();
        if (!rows.length) {
            showChartError("environmentYieldChart", "No matching annual production and climate records.");
            body.replaceChildren();
            const tr = document.createElement("tr"), td = document.createElement("td"); td.colSpan = 6; td.textContent = "No matched annual records for these filters."; tr.appendChild(td); body.appendChild(tr);
            return;
        }
        const mode = chartViewMode("environmentTrendScale");
        charts.environmentYield = createChart("environmentYieldChart", {
            type: "line",
            data: { labels: rows.map(row => row.year), datasets: [
                { label: chartSeriesLabel("Yield (kg/ha)", mode), data: chartSeriesValues(rows.map(row => row.yield_value), mode), borderColor: "#23834e", yAxisID: "y", tension: 0.25 },
                { label: chartSeriesLabel("Rainfall (mm/year)", mode), data: chartSeriesValues(rows.map(row => row.rainfall), mode), borderColor: "#398bce", yAxisID: mode === "indexed" ? "y" : "y1", tension: 0.25 },
                { label: chartSeriesLabel("Mean temperature (°C)", mode), data: chartSeriesValues(rows.map(row => row.mean_temperature), mode), borderColor: "#e58b45", yAxisID: mode === "indexed" ? "y" : "y2", tension: 0.25 },
            ] },
            options: { responsive: true, maintainAspectRatio: false, scales: {
                y: { type: "linear", position: "left", beginAtZero: true, title: { display: true, text: chartAxisLabel("Yield (kg/ha)", mode) } },
                y1: { type: "linear", position: "right", beginAtZero: true, display: mode !== "indexed", grid: { drawOnChartArea: false }, title: { display: true, text: chartAxisLabel("Rainfall (mm)", mode) } },
                y2: { type: "linear", position: "right", offset: true, beginAtZero: true, display: mode !== "indexed", grid: { drawOnChartArea: false }, title: { display: true, text: chartAxisLabel("Temperature (°C)", mode) } },
            } },
        });
        body.replaceChildren();
        rows.forEach(item => {
            const tr = document.createElement("tr");
            [item.year, item.yield_value, item.rainfall, item.mean_temperature, item.mean_humidity, item.solar_radiation].forEach((value, index) => {
                const td = document.createElement("td"); td.textContent = value == null ? "N/A" : index === 0 ? String(value) : formatNumber(value); tr.appendChild(td);
            });
            body.appendChild(tr);
        });
    } catch (error) {
        console.error("Climate and production comparison error:", error);
        showChartError("environmentYieldChart", "Unable to load matched annual records.");
    }
}

async function loadClimateAnalysis() {

    try {

        const [summary, trends, regions] = await Promise.all([
            fetchJSON("/api/climate/summary"),
            fetchJSON("/api/climate/trends"),
            fetchJSON("/api/climate/regions")
        ]);

        const data = summary.data;
        const availableDistricts = analyticsFilters?.districts?.length || 77;

        // Summary cards

        setText("climateRecords", formatNumber(data.total_records));
        setText("climateDistricts", `${formatNumber(data.total_districts)} / ${formatNumber(availableDistricts)}`);
        setText("climateDistrictsNote", "districts with climate data / districts listed");
        setText("climateHumidity", data.average_humidity == null ? "N/A" : `${formatNumber(data.average_humidity)}%`);
        setText("climateSolar", data.average_solar_radiation == null ? "N/A" : formatNumber(data.average_solar_radiation));

        setText(
            "climateRainfall",
            data.average_rainfall == null
                ? "N/A"
                : formatNumber(data.average_rainfall) + " mm"
        );

        setText(
            "climateTemperature",
            data.average_temperature == null
                ? "N/A"
                : formatNumber(data.average_temperature) + " °C"
        );


        // Yearly climate trends

        const yearlyData = trends.data;
        fillDataList("climateTrendYearOptions", yearlyData, "climate_year");
        const climateYearSearch = document.getElementById("climateTrendYearSearch");
        const climateYearTerm = climateYearSearch?.value.trim() || "";
        const focusedClimateYear = climateYearTerm && yearlyData.some(row => String(row.climate_year) === climateYearTerm)
            ? climateYearTerm
            : null;
        const firstClimateYear = yearlyData[0]?.climate_year;
        const latestClimateYear = yearlyData[yearlyData.length - 1]?.climate_year;
        setText("climateYearRange", firstClimateYear && latestClimateYear ? `${firstClimateYear}–${latestClimateYear}` : "N/A");
        setText("climateYearCount", `${yearlyData.length} recorded Gregorian years`);
        setText("climateTrendYearMessage", !climateYearTerm
            ? "Climate trend charts use Gregorian years (AD). Search a year to highlight it across the climate charts."
            : focusedClimateYear
                ? `Highlighted ${focusedClimateYear} AD across the climate trend charts.`
                : `No climate trend year matches “${climateYearTerm}”. Choose a year from the suggestions.`);

        if (!yearlyData.length) {
            showChartError(
                "climateRainfallChart",
                "No rainfall records available."
            );

            showChartError(
                "climateTemperatureChart",
                "No temperature records available."
            );

        } else {

            const years = yearlyData.map(item => item.climate_year);
            const mode = chartViewMode("climateTrendScale");
            const pointRadius = yearlyData.map(item => focusedClimateYear && String(item.climate_year) === String(focusedClimateYear) ? 7 : 3);

            if (charts.climateRainfall) {
                charts.climateRainfall.destroy();
            }

            charts.climateRainfall = createChart(
                "climateRainfallChart",
                {
                    type: "line",

                    data: {
                        labels: years,

                        datasets: [{
                            label: chartSeriesLabel("Average rainfall (mm)", mode),

                            data: chartSeriesValues(yearlyData.map(item =>
                                item.average_rainfall == null
                                    ? null
                                    : Number(item.average_rainfall)
                            ), mode),

                            borderColor: "#398bce",
                            backgroundColor: "rgba(57,139,206,0.12)",
                            fill: true,
                            tension: 0.35,
                            borderWidth: 3,
                            pointRadius,
                            pointBackgroundColor: pointRadius.map(radius => radius > 3 ? "#d88a2b" : "#398bce")
                        }]
                    },

                    options: {
                        responsive: true,
                        maintainAspectRatio: false,

                        scales: {
                            y: {
                                beginAtZero: true,
                                title: {
                                    display: true,
                                    text: chartAxisLabel("Rainfall (mm)", mode)
                                }
                            }
                        }
                    }
                }
            );


            if (charts.climateTemperature) {
                charts.climateTemperature.destroy();
            }

            charts.climateTemperature = createChart(
                "climateTemperatureChart",
                {
                    type: "line",

                    data: {
                        labels: years,

                        datasets: [{
                            label: chartSeriesLabel("Average temperature (°C)", mode),

                            data: chartSeriesValues(yearlyData.map(item =>
                                item.average_temperature == null
                                    ? null
                                    : Number(item.average_temperature)
                            ), mode),

                            borderColor: "#e58b45",
                            backgroundColor: "rgba(229,139,69,0.12)",
                            fill: true,
                            tension: 0.35,
                            borderWidth: 3,
                            pointRadius,
                            pointBackgroundColor: pointRadius.map(radius => radius > 3 ? "#d88a2b" : "#e58b45")
                        }]
                    },

                    options: {
                        responsive: true,
                        maintainAspectRatio: false,

                        scales: {
                            y: {
                                title: {
                                    display: true,
                                    text: chartAxisLabel("Temperature (°C)", mode)
                                }
                            }
                        }
                    }
                }
            );

            createClimateFactorChart("climateHumidityChart", "Average Humidity (%)", yearlyData, "average_humidity", "#7858a6", focusedClimateYear);
            createClimateFactorChart("climateSolarChart", "Solar Radiation", yearlyData, "average_solar_radiation", "#d2a52b", focusedClimateYear);
        }


        // Regional comparison

        const regionData = regions.data;

        if (!regionData.length) {

            showChartError(
                "climateRegionChart",
                "No regional climate records available."
            );

        } else {

            if (charts.climateRegion) {
                charts.climateRegion.destroy();
            }

            charts.climateRegion = createChart(
                "climateRegionChart",
                {
                    type: "bar",

                    data: {
                        labels: regionData.map(item => item.region_name),

                        datasets: [
                            {
                                label: "Average Rainfall (mm)",

                                data: regionData.map(item =>
                                    item.average_rainfall == null
                                        ? null
                                        : Number(item.average_rainfall)
                                ),

                                backgroundColor: "#398bce",
                                yAxisID: "y"
                            },

                            {
                                label: "Average Temperature (°C)",

                                data: regionData.map(item =>
                                    item.average_temperature == null
                                        ? null
                                        : Number(item.average_temperature)
                                ),

                                backgroundColor: "#e58b45",
                                yAxisID: "y1"
                            }
                        ]
                    },

                    options: {
                        responsive: true,
                        maintainAspectRatio: false,

                        scales: {
                            y: {
                                type: "linear",
                                position: "left",
                                beginAtZero: true,
                                title: {
                                    display: true,
                                    text: "Rainfall (mm)"
                                }
                            },

                            y1: {
                                type: "linear",
                                position: "right",
                                grid: {
                                    drawOnChartArea: false
                                },
                                title: {
                                    display: true,
                                    text: "Temperature (°C)"
                                }
                            }
                        }
                    }
                }
            );
        }


        // Regional climate table

        const tableBody = document.getElementById("climateTableBody");

        if (tableBody) {

            tableBody.replaceChildren();

            regionData.forEach(region => {

                const row = document.createElement("tr");

                const values = [
                    region.region_name,
                    formatNumber(region.total_districts),
                    formatNumber(region.total_records),
                    region.average_rainfall == null
                        ? "N/A"
                        : formatNumber(region.average_rainfall),
                    region.average_temperature == null
                        ? "N/A"
                        : formatNumber(region.average_temperature),
                    region.average_humidity == null ? "N/A" : formatNumber(region.average_humidity),
                    region.average_solar_radiation == null ? "N/A" : formatNumber(region.average_solar_radiation)
                ];

                values.forEach(value => {

                    const cell = document.createElement("td");
                    cell.textContent = value;
                    row.appendChild(cell);

                });

                tableBody.appendChild(row);

            });
        }

        console.log("Climate analysis loaded successfully.");

    } catch (error) {

        console.error("Climate analysis error:", error);

        setText("climateRecords", "Unavailable");
        setText("climateRainfall", "Unavailable");
        setText("climateTemperature", "Unavailable");
        setText("climateDistricts", "Unavailable");
        setText("climateHumidity", "Unavailable");
        setText("climateSolar", "Unavailable");

        const tableBody = document.getElementById("climateTableBody");

        if (tableBody) {
            tableBody.innerHTML =
                '<tr><td colspan="7">Unable to load climate data.</td></tr>';
        }
    }
}

function createClimateFactorChart(canvasId, label, rows, key, color, focusedYear = null) {
    const mode = chartViewMode("climateTrendScale");
    const existingKey = canvasId === "climateHumidityChart" ? "climateHumidityChart" : "climateSolarChart";
    if (charts[existingKey]) charts[existingKey].destroy();
    charts[existingKey] = createChart(canvasId, {
        type: "line",
        data: { labels: rows.map(item => item.climate_year), datasets: [{
            label: chartSeriesLabel(label, mode), data: chartSeriesValues(rows.map(item => item[key] == null ? null : Number(item[key])), mode),
            borderColor: color, backgroundColor: `${color}22`, fill: true, tension: 0.3, borderWidth: 3,
            pointRadius: rows.map(item => focusedYear && String(item.climate_year) === String(focusedYear) ? 7 : 3),
            pointBackgroundColor: rows.map(item => focusedYear && String(item.climate_year) === String(focusedYear) ? "#d88a2b" : color),
        }] },
        options: { responsive: true, maintainAspectRatio: false, scales: { y: { beginAtZero: true, title: { display: true, text: chartAxisLabel(label, mode) } } } },
    });
}
// =====================================
// DISTRICT ANALYSIS
// =====================================

async function loadDistrictFilters() {
    const result = await fetchJSON("/api/districts/filters");
    analyticsFilters = result;
    fillSelect("districtCropFilter", result.crops, "crop_name", "crop_id", "All Crops");
    fillSelect("districtYearFilter", result.years, "production_year", "production_year", "All Years");
    fillSelect("districtRegionFilter", result.regions, "region_name", "region_id", "All Ecological Regions");
    fillSelect("districtProvinceFilter", result.provinces, "province_name", "province_id", "All Provinces");
    fillSelect("districtSelectFilter", result.districts, "district_name", "district_id", "All Districts");
    setupLocationFilterGroups([
        { region: "districtRegionFilter", province: "districtProvinceFilter", district: "districtSelectFilter" },
    ]);
}


async function loadDistrictAnalysis() {

    const message = document.getElementById("districtMessage");
    const tableBody = document.getElementById("districtTableBody");

    try {

        const cropId = document.getElementById(
            "districtCropFilter"
        ).value;

        const year = document.getElementById(
            "districtYearFilter"
        ).value;
        const regionId = document.getElementById("districtRegionFilter").value;
        const provinceId = document.getElementById("districtProvinceFilter").value;
        const districtId = document.getElementById("districtSelectFilter").value;

        const params = new URLSearchParams();

        if (cropId) params.set("crop_id", cropId);
        if (year) params.set("year", year);
        if (regionId) params.set("region_id", regionId);
        if (provinceId) params.set("province_id", provinceId);
        if (districtId) params.set("district_id", districtId);

        const result = await fetchJSON(
            `/api/districts/analysis?${params.toString()}`
        );

        const districts = result.data;

        if (charts.district) {
            charts.district.destroy();
            charts.district = null;
        }

        if (tableBody) {
            tableBody.replaceChildren();
        }

        if (!districts.length) {

            setText("districtCount", "0");
            setText("districtProduction", "0");
            setText("districtArea", "0");
            setText("districtYield", "0");

            if (message) {
                message.textContent = "No district records found for these filters.";
            }

            if (tableBody) {
                const row = document.createElement("tr");
                const cell = document.createElement("td");

                cell.colSpan = 8;
                cell.textContent = "No matching district records found.";

                row.appendChild(cell);
                tableBody.appendChild(row);
            }

            return;
        }

        // Calculate national totals for selected filters

        const totalProduction = districts.reduce(
            (sum, item) =>
                sum + Number(item.total_production || 0),
            0
        );

        const totalArea = districts.reduce(
            (sum, item) =>
                sum + Number(item.total_area || 0),
            0
        );

        const weightedYield = totalArea > 0
            ? totalProduction * 1000 / totalArea
            : 0;


        // Update summary cards

        setText("districtCount", districts.length);

        setText(
            "districtProduction",
            formatNumber(totalProduction)
        );

        setText(
            "districtArea",
            formatNumber(totalArea)
        );

        setText(
            "districtYield",
            formatNumber(weightedYield)
        );


        // Update status message

        if (message) {
            message.textContent =
                `Showing ${districts.length} districts with matching production records.`;
        }


        // Build district table

        districts.forEach((district, index) => {

            const row = document.createElement("tr");

            const values = [
                index + 1,
                district.district_name,
                district.province_name,
                district.region_name,
                formatNumber(district.total_crops),
                formatNumber(district.total_production),
                formatNumber(district.total_area),
                formatNumber(district.weighted_yield)
            ];

            values.forEach(value => {

                const cell = document.createElement("td");
                cell.textContent = value;
                row.appendChild(cell);

            });

            tableBody.appendChild(row);

        });


        // Build top 15 production chart

        const topDistricts = districts.slice(0, 15);

        charts.district = createChart("districtChart", {

            type: "bar",

            data: {

                labels: topDistricts.map(
                    item => item.district_name
                ),

                datasets: [{

                    label: "Production (Tonnes)",

                    data: topDistricts.map(
                        item => Number(item.total_production || 0)
                    ),

                    backgroundColor: "#398b5d",
                    borderRadius: 6

                }]

            },

            options: {

                indexAxis: "y",

                responsive: true,
                maintainAspectRatio: false,

                plugins: {
                    legend: {
                        display: false
                    }
                },

                scales: {

                    x: {
                        beginAtZero: true,

                        title: {
                            display: true,
                            text: "Production (Tonnes)"
                        }
                    }

                }

            }

        });

        console.log("District analysis loaded.");

    } catch (error) {

        console.error("District analysis error:", error);

        setText("districtCount", "Unavailable");
        setText("districtProduction", "Unavailable");
        setText("districtArea", "Unavailable");
        setText("districtYield", "Unavailable");

        if (message) {
            message.textContent = "Unable to load district analysis.";
        }

        if (tableBody) {

            tableBody.replaceChildren();

            const row = document.createElement("tr");
            const cell = document.createElement("td");

            cell.colSpan = 8;
            cell.textContent = "Unable to load district data.";

            row.appendChild(cell);
            tableBody.appendChild(row);
        }
    }
}

// =====================================
// INITIALIZE CURRENT PAGE
// =====================================

function applyQuerySelection(pairs) {
    const query = new URLSearchParams(window.location.search);
    pairs.forEach(([key, id]) => {
        const value = query.get(key);
        const select = document.getElementById(id);
        if (value && select && [...select.options].some(option => option.value === value)) {
            select.value = value;
            select.dispatchEvent(new Event("change", { bubbles: true }));
        }
    });
}

function downloadCsv(report, params) {
    const query = new URLSearchParams(params || "");
    query.set("report", report);
    window.location.assign(`/api/export.csv?${query.toString()}`);
}

function initializeGlobalSearch() {
    const input = document.getElementById("globalSearch");
    const results = document.getElementById("searchResults");
    if (!input || !results) return;
    let timer;
    input.addEventListener("input", () => {
        clearTimeout(timer);
        const term = input.value.trim();
        if (term.length < 2) { results.hidden = true; results.replaceChildren(); return; }
        timer = setTimeout(async () => {
            try {
                const response = await fetchJSON(`/api/search?q=${encodeURIComponent(term)}`);
                results.replaceChildren();
                response.data.forEach(item => {
                    const link = document.createElement("a");
                    const routes = {
                        crop: `/trends?crop_id=${item.id}`,
                        district: `/districts?district_id=${item.id}`,
                        province: `/districts?province_id=${item.id}`,
                        region: `/districts?region_id=${item.id}`,
                    };
                    link.href = routes[item.kind] || "/dashboard";
                    link.textContent = `${item.label} · ${item.kind}`;
                    results.appendChild(link);
                });
                if (!response.data.length) { const empty = document.createElement("p"); empty.textContent = "No matching records."; results.appendChild(empty); }
                results.hidden = false;
            } catch (error) { results.hidden = true; console.warn("Search unavailable", error); }
        }, 200);
    });
    document.addEventListener("click", event => { if (!results.contains(event.target) && event.target !== input) results.hidden = true; });
}

async function initializePage() {
    console.log("FLORA page:", currentPage);
    initializeGlobalSearch();
    try {
        if (currentPage === "dashboard") {
            await loadFilters();
            applyQuerySelection([["crop_id", "dashboardCropFilter"], ["year", "dashboardYearFilter"], ["region_id", "dashboardRegionFilter"], ["province_id", "dashboardProvinceFilter"], ["district_id", "dashboardDistrictFilter"]]);
            await loadDashboardAnalysis();
            ["dashboardCropFilter", "dashboardYearFilter", "dashboardRegionFilter", "dashboardProvinceFilter", "dashboardDistrictFilter", "dashboardTrendScale"].forEach(id => document.getElementById(id)?.addEventListener("change", loadDashboardAnalysis));
            document.getElementById("dashboardReset")?.addEventListener("click", () => {
                ["dashboardCropFilter", "dashboardYearFilter", "dashboardRegionFilter", "dashboardProvinceFilter", "dashboardDistrictFilter"].forEach(id => { const select = document.getElementById(id); if (select) select.value = ""; });
                document.getElementById("dashboardRegionFilter")?.dispatchEvent(new Event("change", { bubbles: true }));
                loadDashboardAnalysis();
            });
        } else if (currentPage === "regional") {
            await loadFilters();
            await initializeNepalMap();
            ["mapCropFilter", "mapYearFilter", "mapRegionFilter", "mapProvinceFilter", "mapDistrictFilter", "mapMetricFilter"].forEach(id => document.getElementById(id)?.addEventListener("change", updateNepalMap));
            document.getElementById("mapCsvButton")?.addEventListener("click", () => downloadCsv("districts", currentMapFilters()));
        } else if (currentPage === "trends") {
            await loadFilters();
            applyQuerySelection([["crop_id", "cropFilter"], ["region_id", "trendRegionFilter"], ["province_id", "trendProvinceFilter"], ["district_id", "trendDistrictFilter"]]);
            await Promise.all([loadProductionChart(), loadDataCoverage()]);
            ["cropFilter", "trendRegionFilter", "trendProvinceFilter", "trendDistrictFilter", "trendStartYear", "trendEndYear", "trendScale"].forEach(id => document.getElementById(id)?.addEventListener("change", loadProductionChart));
            bindYearSearch("trendYearSearch", ["trendEndYear"], "trendEndYear", "trendYearSearchMessage");
        } else if (currentPage === "comparison") {
            await loadFilters();
            applyQuerySelection([["year", "yearFilter"], ["region_id", "regionFilter"], ["province_id", "provinceFilter"], ["district_id", "comparisonDistrictFilter"]]);
            await Promise.all([loadCropChart(), loadDataCoverage()]);
            ["yearFilter", "regionFilter", "provinceFilter", "comparisonDistrictFilter"].forEach(id => document.getElementById(id)?.addEventListener("change", loadCropChart));
            ["comparisonMetric", "comparisonScale"].forEach(id => document.getElementById(id)?.addEventListener("change", loadCropChart));
            let cropSearchTimer;
            document.getElementById("comparisonCropSearch")?.addEventListener("input", () => {
                clearTimeout(cropSearchTimer);
                cropSearchTimer = setTimeout(loadCropChart, 200);
            });
            document.getElementById("comparisonCsvButton")?.addEventListener("click", () => {
                const params = new URLSearchParams();
                [["yearFilter", "year"], ["regionFilter", "region_id"], ["provinceFilter", "province_id"], ["comparisonDistrictFilter", "district_id"]]
                    .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
                const cropSearch = document.getElementById("comparisonCropSearch")?.value.trim();
                if (cropSearch) params.set("crop_search", cropSearch);
                downloadCsv("crops", params);
            });
        } else if (currentPage === "prediction") {
            await loadPredictionFilters();
            applyQuerySelection([["crop_id", "predictionCrop"], ["region_id", "predictionRegion"], ["province_id", "predictionProvince"], ["district_id", "predictionDistrict"]]);
            const runPrediction = () => loadYieldPrediction();
            document.getElementById("predictionButton")?.addEventListener("click", runPrediction);
            document.getElementById("predictionCrop")?.addEventListener("change", runPrediction);
            document.getElementById("predictionRegion")?.addEventListener("change", runPrediction);
            ["predictionProvince", "predictionDistrict", "expectedRainfall", "expectedTemperature"].forEach(id => document.getElementById(id)?.addEventListener("change", runPrediction));
            if (document.getElementById("predictionCrop")?.value) await runPrediction();
        } else if (currentPage === "districts") {
            await loadDistrictFilters();
            applyQuerySelection([["crop_id", "districtCropFilter"], ["year", "districtYearFilter"], ["region_id", "districtRegionFilter"], ["province_id", "districtProvinceFilter"], ["district_id", "districtSelectFilter"]]);
            await loadDistrictAnalysis();
            ["districtCropFilter", "districtYearFilter", "districtRegionFilter", "districtProvinceFilter", "districtSelectFilter"].forEach(id => document.getElementById(id)?.addEventListener("change", loadDistrictAnalysis));
            document.getElementById("districtResetButton")?.addEventListener("click", () => {
                ["districtCropFilter", "districtYearFilter", "districtRegionFilter", "districtProvinceFilter", "districtSelectFilter"].forEach(id => { const select = document.getElementById(id); if (select) select.value = ""; });
                document.getElementById("districtRegionFilter")?.dispatchEvent(new Event("change", { bubbles: true }));
                loadDistrictAnalysis();
            });
            document.getElementById("districtCsvButton")?.addEventListener("click", () => {
                const params = new URLSearchParams();
                [["districtCropFilter", "crop_id"], ["districtYearFilter", "year"], ["districtRegionFilter", "region_id"], ["districtProvinceFilter", "province_id"], ["districtSelectFilter", "district_id"]]
                    .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
                downloadCsv("districts", params);
            });
        } else if (currentPage === "climate") {
            await loadFilters();
            await loadClimateAnalysis();
            await loadEnvironmentYield();
            ["environmentCrop", "environmentYear", "environmentRegion", "environmentProvince", "environmentDistrict", "environmentTrendScale"].forEach(id => document.getElementById(id)?.addEventListener("change", loadEnvironmentYield));
            document.getElementById("climateTrendScale")?.addEventListener("change", loadClimateAnalysis);
            bindYearSearch("climateMatchYearSearch", ["environmentYear"], "environmentYear", "climateMatchCoverage");
            const climateYearSearch = document.getElementById("climateTrendYearSearch");
            climateYearSearch?.addEventListener("change", loadClimateAnalysis);
            climateYearSearch?.addEventListener("keydown", event => {
                if (event.key === "Enter") {
                    event.preventDefault();
                    loadClimateAnalysis();
                }
            });
            document.getElementById("environmentCsvButton")?.addEventListener("click", () => {
                const params = new URLSearchParams();
                [["environmentCrop", "crop_id"], ["environmentYear", "year"], ["environmentRegion", "region_id"], ["environmentProvince", "province_id"], ["environmentDistrict", "district_id"]]
                    .forEach(([id, key]) => { const value = document.getElementById(id)?.value; if (value) params.set(key, value); });
                downloadCsv("environment", params);
            });
        }
    } catch (error) {
        console.error("FLORA initialization error:", error);
        const message = "Some data could not be loaded. Check the database connection and refresh.";
        ["totalProduction", "totalArea", "totalCrops", "totalDistricts"].forEach(id => {
            const el = document.getElementById(id);
            if (el && el.textContent === "Loading...") el.textContent = "Unavailable";
        });
        setText("districtMessage", message);
        setText("predictionMessage", message);
    }
    console.log("FLORA initialization complete.");
}

/* =====================================
   PRODUCTION DATA COVERAGE
===================================== */

async function loadDataCoverage() {
    try {
        const result = await fetchJSON("/api/statistics/coverage");
        const summary = result.summary || {};
        const years = result.years || [];
        const regions = result.regions || [];
        const listedDistricts = summary.total_districts || analyticsFilters?.districts?.length || 77;

        setText("coverageRecords", formatNumber(summary.total_records));
        setText("coverageYears", summary.first_year && summary.latest_year
            ? `${summary.first_year}–${summary.latest_year}`
            : "N/A");
        setText("coverageYearCount", `${formatNumber(summary.total_years)} Nepali agricultural years (BS)`);
        setText("totalCrops", formatNumber(summary.total_crops));
        setText("coverageDistricts", `${formatNumber(summary.districts_with_records)} / ${formatNumber(listedDistricts)}`);

        if (charts.dataCoverage) charts.dataCoverage.destroy();
        if (years.length) {
            charts.dataCoverage = createChart("productionCoverageChart", {
                type: "bar",
                data: {
                    labels: years.map(row => row.production_year),
                    datasets: [{
                        label: "Annual production records",
                        data: years.map(row => Number(row.total_records || 0)),
                        backgroundColor: "#398b5d",
                        borderRadius: 6,
                    }],
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    plugins: { legend: { display: false } },
                    scales: {
                        y: { beginAtZero: true, title: { display: true, text: "Number of records" } },
                        x: { title: { display: true, text: "Agricultural year (BS)" } },
                    },
                },
            });
        } else {
            showChartError("productionCoverageChart", "No annual production records are available.");
        }

        const body = document.getElementById("regionCoverageBody");
        if (body) {
            body.replaceChildren();
            regions.forEach(region => {
                const row = document.createElement("tr");
                const yearRange = region.first_year && region.latest_year
                    ? `${region.first_year}–${region.latest_year}`
                    : "—";
                [
                    region.region_name,
                    `${formatNumber(region.districts_with_records)} / ${formatNumber(region.districts_total)}`,
                    formatNumber(region.total_crops),
                    formatNumber(region.total_records),
                    yearRange,
                ].forEach(value => {
                    const cell = document.createElement("td");
                    cell.textContent = value;
                    row.appendChild(cell);
                });
                body.appendChild(row);
            });
            if (!regions.length) {
                const row = document.createElement("tr");
                const cell = document.createElement("td");
                cell.colSpan = 5;
                cell.textContent = "No regional coverage records are available.";
                row.appendChild(cell);
                body.appendChild(row);
            }
        }
    } catch (error) {
        console.error("Dataset coverage error:", error);
        ["coverageRecords", "coverageYears", "coverageYearCount", "totalCrops", "coverageDistricts"].forEach(id => setText(id, "Unavailable"));
        showChartError("productionCoverageChart", "Unable to load dataset coverage.");
        const body = document.getElementById("regionCoverageBody");
        if (body) body.innerHTML = '<tr><td colspan="5">Unable to load regional coverage.</td></tr>';
    }
}

// =====================================
// START APPLICATION
// =====================================

initializePage();
