"use strict";

function create_plant() {
    let timezone_option = "";
    for (let [loc, zone] of Object.entries(timezone_dict)) {
        if (loc === "America/Chicago") {
            timezone_option += `<option value='${loc}' selected>${zone} ${loc}</option>`;
        } else {
            timezone_option += `<option value='${loc}'>${zone} ${loc}</option>`;
        }
    }
    Swal.fire({
        title: `New Plant`,
        html: `<form id='new_plant_form' action='/site_setting/create_plant'>
                  <div class='row col-md-12'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Plant Code</div>
                        <input id="plant_code"  name="plant_code" maxlength="16" required placeholder="eg.TCGA" autocomplete="off" onkeyup='upper_case(this)'>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Plant Name</div>
                        <input name="plant_name" required placeholder="eg.Texas Campus A" autocomplete="off">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Site</div>
                        <input name="site" required placeholder="eg.FII-USA" autocomplete="off">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Customer</div>
                        <input name="customer" required autocomplete="off">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'> Time Zone</div>
                        <select class='form-control' name='timezone'>${timezone_option}</select>
                    </div>
                  </div>
                </form>
                `,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Create`,
        allowOutsideClick: false,
    }).then(function (result) {
        if (result.isConfirmed) {
            $("#new_plant_form").submit();
        }
    }); // end swal
}

function create_plant_warning() {
    Swal.fire({
        title: `Warning`,
        text: `Only Global Admin can create a new plant.`,
        icon: `warning`,
        confirmButtonColor: "#3085d6",
        allowOutsideClick: false,
        didOpen: () => {
            swal_delay_confirm(2000);
        },
    }); // end swal
}

function edit_plant() {
    const fields = {
        plant_code: "plan_code",
        plant_name: "plan_name",
        site: "site",
        timezone: "timezone",
        customer: "customer",
        status: "status",
    };
    Swal.fire({
        title: "Edit Plant",
        html: document.getElementById("edit-plant-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Save",
        allowOutsideClick: false,
        allowEscapeKey: () => !Swal.isLoading(),
        showLoaderOnConfirm: true,
        didOpen: function () {
            const form = document.getElementById("edit-plant-form");
            for (const [name, id] of Object.entries(fields)) {
                form.elements[name].value = document.getElementById(id).value;
            }
        },
        preConfirm: function () {
            const form = document.getElementById("edit-plant-form");
            if (!form.reportValidity()) return false;

            const values = {};
            for (const name of Object.keys(fields)) {
                values[name] = form.elements[name].value.trim();
            }
            return $.ajax({
                url: form.action,
                method: "POST",
                data: $(form).serialize(),
            }).then(
                function (response) {
                    if (!response || response.status !== "success") {
                        Swal.showValidationMessage("Unable to save the plant.");
                        Swal.getValidationMessage().textContent = (response && response.msg) || "Unable to save the plant.";
                        return false;
                    }
                    return { values: values, message: response.msg };
                },
                function () {
                    Swal.showValidationMessage("Connection error. Please try again.");
                    return false;
                },
            );
        },
    }).then(function (result) {
        if (result.isConfirmed) {
            for (const [name, id] of Object.entries(fields)) {
                document.getElementById(id).value = result.value.values[name];
            }
            show_json_message("success", result.value.message);
        }
    });
}

function add_sap_location() {
    Swal.fire({
        title: "Add SAP Location",
        html: document.getElementById("add-sap-location-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Save SAP Location",
        allowOutsideClick: false,
        preConfirm: function () {
            const form = document.getElementById("add-sap-location-form");
            if (!form.reportValidity()) return false;
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

function upload_sap_location() {
    Swal.fire({
        title: "Upload SAP Locations",
        html: document.getElementById("upload-sap-location-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Upload and Preview",
        allowOutsideClick: false,
        preConfirm: function () {
            const form = document.getElementById("upload-sap-location-form");
            if (!form.reportValidity()) return false;
            Swal.getConfirmButton().disabled = true;
            form.requestSubmit();
            return false;
        },
    });
}

function edit_sap_location(sap_location_id) {
    $(`#department_id_${sap_location_id}`).prop("disabled", false);
    $(`#code_${sap_location_id}`).prop("disabled", false);
    $(`#inventory_type_${sap_location_id}`).prop("disabled", false);
    $(`[id^='count_methods_${sap_location_id}']`).prop("disabled", false);
    $(`#address_${sap_location_id}`).prop("disabled", false);
    $(`#is_active_${sap_location_id}`).removeAttr("data-readonly");
    $(`#edit_button_${sap_location_id}`).hide();
    $(`#save_sap_location_button_${sap_location_id}`).show();
}

function cancel_sap_location(sap_location_id) {
    $(`#department_id_${sap_location_id}`).prop("disabled", true);
    $(`#code_${sap_location_id}`).prop("disabled", true);
    $(`#inventory_type_${sap_location_id}`).prop("disabled", true);
    $(`[id^='count_methods_${sap_location_id}']`).prop("disabled", true);
    $(`#address_${sap_location_id}`).prop("disabled", true);
    $(`#is_active_${sap_location_id}`).prop("data-readonly", "true");
    $(`#edit_button_${sap_location_id}`).show();
    $(`#save_sap_location_button_${sap_location_id}`).hide();
}
