"use strict";

const countBatchTagFields = {
    "PN": { name: "part_number", required: true, maxLength: 80 },
    "SAP Location": { name: "sap_location", required: true, maxLength: 16 },
    "Location": { name: "location", required: true, maxLength: 160 },
    "Sub Location": { name: "sub_location", maxLength: 160 },
    "Tag Number": { name: "tag_number", maxLength: 80, inputMode: "numeric", pattern: "[0-9]*" },
    "Qty": { name: "quantity", type: "number", required: true, min: 0, step: "any" },
    "Counter": { name: "counter_name", maxLength: 160 },
    "Receive Date": { name: "receive_date", placeholder: "YYYY-MM-DD" },
    "S/N": { name: "serial_number", maxLength: 80 },
};

function escape_count_batch_value(value) {
    return String(value ?? "").replace(/[&<>"']/g, (character) => {
        const entities = {
            "&": "&amp;",
            "<": "&lt;",
            ">": "&gt;",
            '"': "&quot;",
            "'": "&#39;",
        };
        return entities[character];
    });
}

function build_count_batch_form_fields(headers, values, readOnlyFields) {
    return headers
        .map((header, index) => {
            const field = countBatchTagFields[header];
            const required = field.required ? "required" : "";
            const maxLength = field.maxLength ? `maxlength="${field.maxLength}"` : "";
            const min = field.min !== undefined ? `min="${field.min}"` : "";
            const step = field.step ? `step="${field.step}"` : "";
            const readOnly = readOnlyFields.includes(field.name) ? "readonly" : "";
            const type = field.type || "text";
            const inputMode = field.inputMode ? `inputmode="${field.inputMode}"` : "";
            const pattern = field.pattern ? `pattern="${field.pattern}"` : "";
            const placeholder = field.placeholder ? `placeholder="${field.placeholder}"` : "";
            const value = escape_count_batch_value(values[field.name]);
            return `<div class="input-group mt-2">
                      <label class="input-group-text" for="count-field-${index}" style="min-width: 11em;">${header}</label>
                      <input id="count-field-${index}" class="form-control" name="${field.name}" type="${type}" value="${value}" ${required} ${maxLength} ${min} ${step} ${readOnly} ${inputMode} ${pattern} ${placeholder} autocomplete="off">
                    </div>`;
        })
        .join("");
}

function open_count_batch_form(actionUrl, title, confirmText, values = {}, readOnlyFields = []) {
    const headerElement = document.getElementById("count-batch-headers");
    const csrfInput = document.querySelector("#count-batch-csrf [name=csrfmiddlewaretoken]");
    if (!headerElement || !csrfInput) {
        Swal.fire({
            title: "Unable to open count form",
            text: "The count form could not be initialized. Refresh the page and try again.",
            icon: "error",
        });
        return;
    }

    const headers = JSON.parse(headerElement.textContent);
    const missingHeader = headers.find((header) => !countBatchTagFields[header]);
    if (missingHeader) {
        Swal.fire({
            title: "Unable to open count form",
            text: `The "${missingHeader}" field is not supported. Refresh the page and try again.`,
            icon: "error",
        });
        return;
    }

    const formFields = build_count_batch_form_fields(headers, values, readOnlyFields);
    Swal.fire({
        title,
        html: `<form id="count-batch-record-form" action="${actionUrl}" method="post">
                 <input type="hidden" name="csrfmiddlewaretoken" value="${escape_count_batch_value(csrfInput.value)}">
                 ${formFields}
               </form>`,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: confirmText,
        allowOutsideClick: false,
        didOpen: () => {
            Swal.getHtmlContainer().querySelector('input:not([readonly]):not([type="hidden"])').focus();
        },
        preConfirm: () => {
            const form = document.getElementById("count-batch-record-form");
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

function upload_count_batch() {
    Swal.fire({
        title: "Upload Completed Count Template",
        html: document.getElementById("count-upload-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Upload",
        allowOutsideClick: false,
        preConfirm: function () {
            const form = document.getElementById("count-upload-form");
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

function add_count_record(actionUrl) {
    open_count_batch_form(actionUrl, "Add Count Record", "Add Record");
}

function confirm_reverse(batch_id) {
    Swal.fire({
        title: "Reverse Batch Records?",
        text: "You are about to reverse all count results in this batch.",
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#d33",
        cancelButtonColor: "#3085d6",
        didOpen: () => {
            swal_delay_confirm(2000);
        },
    }).then((result) => {
        if (result.isConfirmed) {
            show_loader(true);
            window.location.href = `/count/count_batch_revoke_tag/${batch_id}`;
        }
    });
}

function edit_imported_record(button, actionUrl) {
    const values = {
        part_number: button.dataset.partNumber,
        sap_location: button.dataset.sapLocation,
        location: button.dataset.location,
        sub_location: button.dataset.subLocation,
        tag_number: button.dataset.tagNumber,
        quantity: button.dataset.quantity,
        counter_name: button.dataset.counterName,
        receive_date: button.dataset.receiveDate,
        serial_number: button.dataset.serialNumber,
    };
    open_count_batch_form(actionUrl, "Edit Count Record", "Save", values, ["part_number"]);
}
