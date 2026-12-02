"use strict";
$("input").attr("autocomplete", "off");

function upper_case(elem) {
    $(elem).val($(elem).val().toUpperCase());
}

function show_under_developing() {
    Swal.fire({
        title: "Under Development",
        text: "This feature is under development.",
    });
}

function show_loader(show_text = false) {
    $("body").addClass("loader-open");
    $("#loader-modal").show();
    if (show_text) {
        $("#loader-modal-text").show();
    } else {
        $("#loader-modal-text").hide();
    }
}

function hide_loader() {
    $("#loader-modal").hide();
    $("#loader-modal-text").hide();
    $("body").removeClass("loader-open");
}

document.addEventListener("DOMContentLoaded", () => {
    const ICON_NONE = "fa-sort";
    const ICON_ASC = "fa-caret-up";
    const ICON_DESC = "fa-caret-down";

    /**
     * Init sortable tables:
     * - normal sort: sortTable()
     * - grouped sort: sortGroupedTable() if table has class "grouped-sort"
     */
    const initSortableTables = (root = document) => {
        const tables = root.querySelectorAll(".sortable-table");

        tables.forEach((table) => {
            const headers = table.querySelectorAll("thead th");
            if (!headers || headers.length === 0) return;

            headers.forEach((header, index) => {
                // Skip if already initialized
                if (header.dataset.arrowAdded === "true") return;

                // Make header clickable
                header.style.cursor = "pointer";

                // Add default icon
                const icon = document.createElement("i");
                icon.className = "fas " + ICON_NONE;
                icon.style.marginLeft = "8px";
                header.appendChild(icon);

                // Init state
                header.dataset.sortDir = "none";
                header.dataset.arrowAdded = "true";

                header.addEventListener("click", () => {
                    // Reset other headers
                    headers.forEach((th, i) => {
                        if (i !== index) {
                            const otherIcon = th.querySelector("svg");
                            if (otherIcon) {
                                otherIcon.classList.remove(ICON_ASC, ICON_DESC);
                                otherIcon.classList.add(ICON_NONE);
                            }
                            th.dataset.sortDir = "none";
                        }
                    });

                    // Toggle direction
                    const prevDir = header.dataset.sortDir;
                    const nextDir = prevDir === "asc" ? "desc" : "asc";
                    header.dataset.sortDir = nextDir;

                    // Update icon
                    const activeIcon = header.querySelector("svg");
                    if (activeIcon) {
                        activeIcon.classList.remove(ICON_ASC, ICON_DESC, ICON_NONE);
                        activeIcon.classList.add(nextDir === "asc" ? ICON_ASC : ICON_DESC);
                    }

                    const asc = nextDir === "asc";

                    // Grouped sort if table has class "grouped-sort"
                    if (table.classList.contains("grouped-sort")) {
                        sortGroupedTable(table, index, asc);
                    } else {
                        sortTable(table, index, asc);
                    }
                });
            });
        });
    };

    /**
     * Get comparable value from a cell:
     * - data-sort has priority if present
     * - otherwise use textContent
     */
    const getComparableValue = (cell) => {
        if (!cell) return { type: "string", value: "" };

        const ds = cell.getAttribute("data-sort");
        if (ds !== null) return tryParseValue(ds);

        const text = (cell.textContent || "").trim();
        return tryParseValue(text);
    };

    /**
     * Parse a raw value into a type:
     * - number (supports commas and %)
     * - date (Date.parse)
     * - string (lowercased)
     */
    const tryParseValue = (raw) => {
        const text = String(raw).trim();
        if (text === "") return { type: "string", value: "" };

        // Percent like "12.3%"
        if (/^-?\s*\d[\d,\s]*\.?\d*\s*%$/.test(text)) {
            const num = parseFloat(text.replace(/[,\s%]/g, ""));
            if (!isNaN(num)) return { type: "number", value: num };
        }

        // Number like "1,234.5"
        const numCandidate = text.replace(/,/g, "");
        if (/^-?\d+(\.\d+)?$/.test(numCandidate)) {
            const num = parseFloat(numCandidate);
            if (!isNaN(num)) return { type: "number", value: num };
        }

        // Date parse
        const t = Date.parse(text);
        if (!isNaN(t)) return { type: "date", value: t };

        return { type: "string", value: text.toLowerCase() };
    };

    /**
     * Normal sort: sort rows directly in tbody.
     * Keeps stable order for equal values.
     */
    const sortTable = (table, columnIndex, isAscending) => {
        const tbody = table.querySelector("tbody");
        if (!tbody) return;

        const rows = Array.from(tbody.querySelectorAll("tr"));

        const enriched = rows.map((row, idx) => {
            const cell = row.children[columnIndex];
            const cmp = getComparableValue(cell);
            return { row, idx, cmp };
        });

        enriched.sort((a, b) => {
            const typeOrder = { number: 0, date: 1, string: 2 };

            if (a.cmp.type !== b.cmp.type) {
                const diff = typeOrder[a.cmp.type] - typeOrder[b.cmp.type];
                return isAscending ? diff : -diff;
            }

            if (a.cmp.value < b.cmp.value) return isAscending ? -1 : 1;
            if (a.cmp.value > b.cmp.value) return isAscending ? 1 : -1;

            // Stable sort
            return a.idx - b.idx;
        });

        const frag = document.createDocumentFragment();
        enriched.forEach((e) => frag.appendChild(e.row));
        tbody.appendChild(frag);
    };

    /**
     * Grouped sort:
     * - Groups are built by data-group-id
     * - Only the "parent" row decides the sort key (data-row-type="parent")
     * - Then the whole group moves together (children follow the parent)
     * - Group internal order is preserved
     */
    const sortGroupedTable = (table, columnIndex, isAscending) => {
        const tbody = table.querySelector("tbody");
        if (!tbody) return;

        const rows = Array.from(tbody.querySelectorAll("tr"));

        // Build groups by data-group-id
        const groups = new Map();

        rows.forEach((row, idx) => {
            const gid = row.dataset.groupId || `__row_${idx}`; // fallback: own group
            if (!groups.has(gid)) {
                groups.set(gid, {
                    gid: gid,
                    rows: [],
                    parentRow: null,
                    firstIdx: idx, // for stable ordering
                });
            }
            const g = groups.get(gid);
            g.rows.push(row);

            if (row.dataset.rowType === "parent") {
                g.parentRow = row;
            }
        });

        const groupList = Array.from(groups.values());

        // Compute key from parent row (or first row if parent missing)
        const enriched = groupList.map((g) => {
            const parent = g.parentRow || g.rows[0];
            const cell = parent && parent.children ? parent.children[columnIndex] : null;
            const cmp = getComparableValue(cell);
            return { g, cmp };
        });

        enriched.sort((a, b) => {
            const typeOrder = { number: 0, date: 1, string: 2 };

            if (a.cmp.type !== b.cmp.type) {
                const diff = typeOrder[a.cmp.type] - typeOrder[b.cmp.type];
                return isAscending ? diff : -diff;
            }

            if (a.cmp.value < b.cmp.value) return isAscending ? -1 : 1;
            if (a.cmp.value > b.cmp.value) return isAscending ? 1 : -1;

            // Stable by first row position
            return a.g.firstIdx - b.g.firstIdx;
        });

        // Rebuild tbody: append group rows in sorted order
        const frag = document.createDocumentFragment();
        enriched.forEach(({ g }) => {
            g.rows.forEach((r) => frag.appendChild(r));
        });
        tbody.appendChild(frag);
    };

    // Init once on DOM ready
    initSortableTables();
});

function getFilenameFromDisposition(headerValue, fallback = "download") {
    if (!headerValue) return fallback;

    // Prefer RFC 5987 filename*=UTF-8''... if present
    const utf8Match = headerValue.match(/filename\*=UTF-8''([^;\s]+)/i);
    if (utf8Match && utf8Match[1]) {
        return decodeURIComponent(utf8Match[1]);
    }

    // Standard filename="..." or filename=...
    const asciiMatch = headerValue.match(/filename="?([^";\n]+)"?/i);
    if (asciiMatch && asciiMatch[1]) {
        return asciiMatch[1].trim();
    }

    return fallback;
}

async function downloadFromBackend(url) {
    show_loader(true);
    try {
        const response = await fetch(url);
        const contentType = response.headers.get("Content-Type") || "";
        if (/^application\/(?:[\w.-]+\+)?json(?:\s*;|$)/i.test(contentType)) {
            const result = await response.clone().json();
            if (result.status === "error") {
                show_top_right_error(result.msg || `Download failed (${response.status})`);
                return;
            }
        }
        if (!response.ok) {
            throw new Error(`Download failed (${response.status})`);
        }

        const disposition = response.headers.get("Content-Disposition");
        const filename = getFilenameFromDisposition(disposition);

        const blob = await response.blob();
        const objectUrl = URL.createObjectURL(blob);

        const link = document.createElement("a");
        link.href = objectUrl;
        link.download = filename;
        document.body.appendChild(link);
        link.click();
        link.remove();

        URL.revokeObjectURL(objectUrl);
    } finally {
        hide_loader();
    }
}
