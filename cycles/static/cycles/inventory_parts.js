"use strict";

function show_part_form(template_id, form_id, title, confirm_text) {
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

function add_part() {
    show_part_form("part-manual-template", "part-manual-form", "Manual Add P/N", "Add P/N");
}

function upload_parts() {
    show_part_form("part-upload-template", "part-upload-form", "Upload PN List", "Upload & Validate");
}

function edit_part(part_id) {
    $(`#description_${part_id}`).prop("disabled", false);
    $(`#business_unit_${part_id}`).prop("disabled", false);
    $(`#price_${part_id}`).prop("disabled", false);
    $(`input[name="cs_part"][form="part-edit-${part_id}"]`).prop("disabled", false);
    $(`#edit_button_${part_id}`).hide();
    $(`#save_button_${part_id}`).show();
}
