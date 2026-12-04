"use strict";

function show_sap_part_form(template_id, form_id, title, confirm_text) {
    Swal.fire({
        title: title,
        html: document.getElementById(template_id).innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: confirm_text,
        allowOutsideClick: false,
        preConfirm: function () {
            const form = document.getElementById(form_id);
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

function add_sap_part() {
    show_sap_part_form("sap-part-manual-template", "sap-part-manual-form", "Manual Add SAP Inventory", "Add Line");
}

function upload_sap_parts() {
    show_sap_part_form("sap-part-upload-template", "sap-part-upload-form", "Upload SAP Inventory", "Upload & Validate");
}

function edit_sap_part(line_id) {
    $(`#quantity_${line_id}`).prop("disabled", false);
    $(`#edit_button_${line_id}`).hide();
    $(`#save_button_${line_id}`).show();
}
