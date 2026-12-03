"use strict";

const locationsBySap = new Map();
for (const location of location_list) {
    if (!locationsBySap.has(location.sap_code)) {
        locationsBySap.set(location.sap_code, []);
    }
    locationsBySap.get(location.sap_code).push(location);
}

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
    $("#start_number, #end_number, #add-range-button").prop("disabled", true);
});

$("#tag-add-location").on("change", function () {
    const selected_sub = $(this).val();
    if (selected_sub === "") {
        $("#start_number").prop("disabled", true);
        $("#end_number").prop("disabled", true);
        $("#add-range-button").prop("disabled", true);
    } else {
        $("#start_number").prop("disabled", false);
        $("#end_number").prop("disabled", false);
        $("#add-range-button").prop("disabled", false);
    }
});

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
