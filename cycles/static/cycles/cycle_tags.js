"use strict";

const locationsBySap = new Map();
const locationData = document.getElementById("cycle-physical-locations");
const locationList = locationData ? JSON.parse(locationData.textContent) : [];
for (const location of locationList) {
    if (!locationsBySap.has(location.sap_code)) {
        locationsBySap.set(location.sap_code, []);
    }
    locationsBySap.get(location.sap_code).push(location);
}

function init_tag_range_form() {
    $("#sap_location").on("change", function () {
        const selected_sap = $(this).val();
        const loc_elem = $("#tag-add-location");
        const options = document.createDocumentFragment();
        const placeholder = document.createElement("option");
        placeholder.value = "";
        placeholder.textContent = selected_sap ? "Select Location" : "Select SAP Location First";
        options.appendChild(placeholder);

        if (selected_sap) {
            for (const item of locationsBySap.get(selected_sap) || []) {
                const option = document.createElement("option");
                option.value = item.loc_name;
                option.textContent = item.loc_name + " / " + item.sap_code;
                options.appendChild(option);
            }
        }

        loc_elem.empty().append(options).prop("disabled", !selected_sap);
        $("#start_number, #end_number").prop("disabled", true);
    });

    $("#tag-add-location").on("change", function () {
        $("#start_number, #end_number").prop("disabled", !$(this).val());
    });
}

function show_tag_range_form(template_id, form_id, title, confirm_text, did_open) {
    Swal.fire({
        title: title,
        html: document.getElementById(template_id).innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: confirm_text,
        allowOutsideClick: false,
        didOpen: did_open,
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

function add_tag_range() {
    show_tag_range_form("tag-range-manual-template", "tag-range-manual-form", "Manual Add Tag Range", "Add Range", init_tag_range_form);
}

function upload_tag_ranges() {
    show_tag_range_form("tag-range-upload-template", "tag-range-upload-form", "Upload Tag Ranges", "Upload & Validate");
}

function confirm_remove(range_id) {
    Swal.fire({
        title: "Are you sure?",
        text: "Remove this unused Tag Range?",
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
            location.href = "/cycles/tag_range_remove/" + range_id;
        }
    });
}
