"use strict";

function show_ex_part_form(template_id, form_id, title, confirm_text) {
    Swal.fire({
        title: title,
        html: document.getElementById(template_id).innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: confirm_text,
        allowOutsideClick: false,
        didOpen: function () {
            const popup = $(Swal.getPopup());
            popup.find(".audit-check-actions [data-check='sap_location_ids']").on("click", function () {
                popup.find("#audit-saps input[name='sap_location_ids']").prop("checked", $(this).attr("data-value") === "1");
            });
        },
        preConfirm: function () {
            const form = document.getElementById(form_id);
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.submit();
            return false;
        },
    });
}

function add_ex_part() {
    show_ex_part_form("ex-part-manual-template", "ex-part-manual-form", "Manual Add Exclusion", "Add Exclusion");
}

function upload_ex_parts() {
    show_ex_part_form("ex-part-upload-template", "ex-part-upload-form", "Upload Exclusions", "Upload & Validate");
}

function remove_ex_part(ex_part_id) {
    Swal.fire({
        title: "Are you sure?",
        text: "Remove this excluded part?",
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Remove`,
        allowOutsideClick: false,
        didOpen: () => {
            swal_delay_confirm(1000);
        },
    }).then((result) => {
        if (result.isConfirmed) {
            location.href = "/cycles/ex_part_delete/" + ex_part_id;
        }
    });
}
