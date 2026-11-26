"use strict";

const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
const entityTabs = document.getElementById("entityTabs");
const recordBody = document.getElementById("recordBody");
const recordHead = document.getElementById("recordHead");
const recordDialog = document.getElementById("recordDialog");
const recordForm = document.getElementById("recordForm");
const entityOrder = ["crops", "provinces", "regions", "districts", "production", "climate"];
const state = { schema: {}, options: {}, entity: "production", offset: 0, limit: 100, total: 0, query: "", editing: null };

const escapeHTML = value => String(value ?? "");
const showMessage = (message, isError = false) => {
    const target = document.getElementById("adminMessage");
    target.textContent = message;
    target.classList.toggle("error-message", isError);
};

async function requestJSON(url, options = {}) {
    const response = await fetch(url, {
        ...options,
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken, ...(options.headers || {}) },
    });
    const result = await response.json();
    if (!response.ok || result.status !== "success") throw new Error(result.message || "Request failed.");
    return result;
}

async function refreshOptions() {
    state.options = await requestJSON("/api/admin/options", { headers: {} });
}

function drawTabs() {
    entityTabs.replaceChildren();
    entityOrder.forEach(key => {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = state.schema[key].label;
        button.className = key === state.entity ? "active" : "";
        button.addEventListener("click", () => {
            state.entity = key;
            state.offset = 0;
            document.getElementById("recordSearch").value = "";
            state.query = "";
            drawTabs();
            refreshOptions().then(loadRecords).catch(error => showMessage(error.message, true));
        });
        entityTabs.appendChild(button);
    });
}

function displayValue(field, value) {
    const optionTypes = { crop_id: "crops", region_id: "regions", province_id: "provinces", district_id: "districts" };
    const type = optionTypes[field];
    if (type) return state.options[type].find(option => Number(option.id) === Number(value))?.label || "—";
    if (field === "production_mt") return `${Number(value || 0).toLocaleString()} t`;
    if (field === "area_ha") return `${Number(value || 0).toLocaleString()} ha`;
    if (field === "mean_temp" || field === "max_temp" || field === "min_temp") return value == null ? "—" : `${value} °C`;
    if (field === "total_rainfall") return value == null ? "—" : `${value} mm`;
    return escapeHTML(value) || "—";
}

async function loadRecords() {
    showMessage("Loading records…");
    const fields = state.schema[state.entity].fields;
    document.getElementById("entityTitle").textContent = state.schema[state.entity].label + " records";
    recordHead.replaceChildren();
    const headerRow = document.createElement("tr");
    ["ID", ...fields.map(field => field.label), "Actions"].forEach(label => {
        const th = document.createElement("th"); th.textContent = label; headerRow.appendChild(th);
    });
    recordHead.appendChild(headerRow);
    try {
        const params = new URLSearchParams({ limit: state.limit, offset: state.offset, q: state.query });
        const result = await requestJSON(`/api/admin/${state.entity}?${params}`, { headers: {} });
        state.total = result.total;
        document.getElementById("recordCount").textContent = `${result.total.toLocaleString()} total`;
        recordBody.replaceChildren();
        if (!result.data.length) {
            const row = document.createElement("tr"); const cell = document.createElement("td");
            cell.colSpan = fields.length + 2; cell.textContent = "No records found."; row.appendChild(cell); recordBody.appendChild(row);
        }
        result.data.forEach(record => {
            const row = document.createElement("tr");
            const idCell = document.createElement("td"); idCell.textContent = record[state.schema[state.entity].id]; row.appendChild(idCell);
            fields.forEach(field => { const cell = document.createElement("td"); cell.textContent = displayValue(field.name, record[field.name]); row.appendChild(cell); });
            const actions = document.createElement("td"); actions.className = "table-actions";
            const edit = document.createElement("button"); edit.type = "button"; edit.className = "button-light"; edit.textContent = "Edit";
            edit.addEventListener("click", () => openEditor(record));
            const remove = document.createElement("button"); remove.type = "button"; remove.className = "button-danger"; remove.textContent = "Delete";
            remove.addEventListener("click", () => deleteRecord(record));
            actions.append(edit, remove); row.appendChild(actions); recordBody.appendChild(row);
        });
        document.getElementById("pageStatus").textContent = state.total ? `${state.offset + 1}–${Math.min(state.offset + state.limit, state.total)} of ${state.total}` : "0 records";
        document.getElementById("previousPage").disabled = state.offset === 0;
        document.getElementById("nextPage").disabled = state.offset + state.limit >= state.total;
        showMessage("");
    } catch (error) { showMessage(error.message, true); }
}

function buildInput(field, value) {
    const selectType = { crop: "crops", region: "regions", province: "provinces", district: "districts" }[field.type];
    let input;
    if (selectType) {
        input = document.createElement("select");
        input.add(new Option("Choose…", ""));
        state.options[selectType].forEach(option => input.add(new Option(option.label, option.id)));
    } else {
        input = document.createElement("input");
        input.type = field.type.includes("number") || ["nonnegative", "optional_nonnegative", "optional_number", "optional_percentage", "integer", "optional_integer", "month"].includes(field.type) ? "number" : "text";
        if (input.type === "number") input.step = ["integer", "optional_integer", "month"].includes(field.type) ? "1" : "any";
        if (["nonnegative", "optional_nonnegative"].includes(field.type)) input.min = "0";
        if (field.type === "optional_percentage") { input.min = "0"; input.max = "100"; }
        if (field.type === "month") { input.min = "1"; input.max = "12"; }
        if (field.type === "year") input.placeholder = "2081/82";
    }
    input.name = field.name;
    input.required = field.required;
    if (value != null) input.value = value;
    const label = document.createElement("label"); label.textContent = field.label; label.appendChild(input);
    return label;
}

function openEditor(record = null) {
    state.editing = record;
    document.getElementById("formTitle").textContent = record ? `Edit ${state.schema[state.entity].label.toLowerCase()}` : `Add ${state.schema[state.entity].label.toLowerCase()}`;
    document.getElementById("formMessage").textContent = "";
    const fields = document.getElementById("recordFields"); fields.replaceChildren();
    state.schema[state.entity].fields.forEach(field => fields.appendChild(buildInput(field, record?.[field.name])));
    recordDialog.showModal();
}

async function deleteRecord(record) {
    const id = record[state.schema[state.entity].id];
    if (!window.confirm(`Delete ${state.schema[state.entity].label.toLowerCase()} record #${id}?`)) return;
    try {
        await requestJSON(`/api/admin/${state.entity}/${id}`, { method: "DELETE" });
        showMessage("Record deleted.");
        await refreshOptions(); await loadRecords();
    } catch (error) { showMessage(error.message, true); }
}

recordForm.addEventListener("submit", async event => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(recordForm).entries());
    for (const field of state.schema[state.entity].fields) {
        if (payload[field.name] === "") payload[field.name] = null;
        else if (["crop", "region", "province", "district", "integer", "optional_integer", "month"].includes(field.type)) payload[field.name] = Number(payload[field.name]);
        else if (["nonnegative", "optional_nonnegative", "optional_number", "optional_percentage"].includes(field.type)) payload[field.name] = Number(payload[field.name]);
    }
    const id = state.editing?.[state.schema[state.entity].id];
    try {
        await requestJSON(id ? `/api/admin/${state.entity}/${id}` : `/api/admin/${state.entity}`, {
            method: id ? "PUT" : "POST", body: JSON.stringify(payload),
        });
        recordDialog.close(); showMessage("Record saved."); await refreshOptions(); await loadRecords();
    } catch (error) { document.getElementById("formMessage").textContent = error.message; }
});

document.getElementById("newRecordButton").addEventListener("click", () => openEditor());
document.getElementById("closeDialog").addEventListener("click", () => recordDialog.close());
document.getElementById("cancelDialog").addEventListener("click", () => recordDialog.close());
document.getElementById("previousPage").addEventListener("click", () => { state.offset = Math.max(0, state.offset - state.limit); loadRecords(); });
document.getElementById("nextPage").addEventListener("click", () => { state.offset += state.limit; loadRecords(); });
let searchTimer;
document.getElementById("recordSearch").addEventListener("input", event => {
    clearTimeout(searchTimer); searchTimer = setTimeout(() => { state.query = event.target.value.trim(); state.offset = 0; loadRecords(); }, 250);
});

(async function initAdmin() {
    try {
        const [schema, options] = await Promise.all([
            requestJSON("/api/admin/schema", { headers: {} }),
            requestJSON("/api/admin/options", { headers: {} }),
        ]);
        state.schema = schema.entities; state.options = options;
        drawTabs(); await loadRecords();
    } catch (error) { showMessage(error.message, true); }
})();
