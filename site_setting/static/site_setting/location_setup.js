"use strict";

$(function () {
    const $department = $("#location-department");
    const $sap = $("#location-sap");
    const options = $sap.find("option").clone();

    function update_sap_locations() {
        const department = $department.val();
        const selected = $sap.val();
        const matching = options.filter(function () {
            return this.value === "" || !department || $(this).attr("data-department") === department;
        });

        $sap.empty().append(matching.clone());
        $sap.val(
            matching.filter(function () {
                return this.value === selected;
            }).length
                ? selected
                : "",
        );
    }

    $department.on("change", update_sap_locations);
    update_sap_locations();
});

function edit_location(location_id) {
    $(`#is_active_${location_id}`).removeAttr("data-readonly");
    $(`#edit_button_${location_id}`).hide();
    $(`#save_button_${location_id}`).show();
}

function upload_locations() {
    Swal.fire({
        title: "Upload Locations",
        html: document.getElementById("upload-location-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Upload",
        allowOutsideClick: false,
        preConfirm: function () {
            const form = document.getElementById("upload-location-form");
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.submit();
            return false;
        },
    });
}

function prepare_edit_form(button) {
    const form = document.getElementById("edit-location-form");
    form.action = button.getAttribute("data-url");
    $("<input>", { type: "hidden", name: "csrfmiddlewaretoken" }).val($("#add-location").attr("data-csrf-token")).appendTo(form);
    return form;
}

function submit_edit_form() {
    const form = document.getElementById("edit-location-form");
    if (!form.reportValidity()) {
        return false;
    }
    Swal.getConfirmButton().disabled = true;
    form.submit();
    return false;
}

function edit_physical_location(button) {
    Swal.fire({
        title: "Edit Location",
        html: `<form id="edit-location-form" method="post">
            <div class="input-group">
                <label class="input-group-text" for="edit-department" style='min-width:11em' >Ownership</label>
                <input class="form-control" id="edit-department" disabled>
            </div>
            <div class="input-group mt-2">
                <label class="input-group-text" for="edit-sap" style='min-width:11em'>SAP Location</label>
                <input class="form-control" id="edit-sap" disabled>
            </div>
            <div class="input-group mt-2">
                <label class="input-group-text" for="edit-location-name"  style='min-width:11em'>Location</label>
                <input class="form-control" id="edit-location-name" name="physical_location" maxlength="160" disabled>
            </div>
            <div class="input-group mt-2">
              <label class="input-group-text" for="edit-location-active" style='min-width:11em' >Active</label>
              <input  id="edit-location-active" name="is_active" type="checkbox" value="active">
            </div>
        </form>`,
        showCancelButton: true,
        confirmButtonText: "Save",
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        allowOutsideClick: false,
        didOpen: function () {
            prepare_edit_form(button);
            $("#edit-department").val(button.getAttribute("data-department"));
            $("#edit-sap").val(button.getAttribute("data-sap"));
            $("#edit-location-name").val(button.getAttribute("data-name"));
            $("#edit-location-active").prop("checked", button.getAttribute("data-active") === "true");
        },
        preConfirm: submit_edit_form,
    });
}

function edit_sub_locations(button) {
    Swal.fire({
        title: "Edit Sub-locations",
        html: `<form id="edit-location-form" method="post">
            <p id="edit-sub-location-parent"></p>
            <div class="px-3" style="max-height: 40vh; overflow-y: auto;">
                <div id="edit-sub-location-list" class="row"></div>
            </div>
            <div class="mt-3">
                <label for="new-sub-location-names">Add sub-locations (comma or newline separated)</label>
                <textarea class="form-control" id="new-sub-location-names" name="new_sub_locations" rows="3"placeholder='Optional; separate names with commas or new lines, eg.
Sub1, Sub2
Sub3, Sub4'></textarea>
            </div>
        </form>`,
        showCancelButton: true,
        confirmButtonText: "Save",
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        allowOutsideClick: false,
        width: "800px",
        didOpen: function () {
            prepare_edit_form(button);
            $("#edit-sub-location-parent").text(button.getAttribute("data-name"));
            const template = document.getElementById(button.getAttribute("data-sub-locations"));
            const $list = $("#edit-sub-location-list");
            template.content.querySelectorAll("[data-id]").forEach(function (item) {
                const id = item.getAttribute("data-id");
                const $column = $("<div>", { class: "col-6 mt-2" });
                const $row = $("<div>", { class: "input-group" }).appendTo($column);
                $("<input>", { type: "hidden", name: "sub_location_id" }).val(id).appendTo($row);
                $("<input>", {
                    class: "form-control",
                    "aria-label": "Sub-location name",
                })
                    .val(item.getAttribute("data-name"))
                    .prop("readOnly", true)
                    .appendTo($row);
                const $label = $("<label>", { class: "input-group-text" });
                $("<input>", { type: "checkbox", class: "me-2", name: `active_${id}`, value: "active" })
                    .prop("checked", item.getAttribute("data-active") === "true")
                    .appendTo($label);
                $label.append(document.createTextNode(" Active")).appendTo($row);
                $list.append($column);
            });
        },
        preConfirm: submit_edit_form,
    });
}

function add_location() {
    const sap_locations = JSON.parse(document.getElementById("location-sap-data").textContent);
    const departments = [...new Set(sap_locations.map((item) => item.department))];
    const button = $("#add-location");

    Swal.fire({
        title: `New Location`,
        html: `<form id='new_location_form' method='post'>
                  <div class='row col-md-12'>
                    <div class='input-group'>
                        <label class='input-group-text' style='min-width:11em' for='new-location-department'>Ownership</label>
                        <select class='form-control' id='new-location-department' required>
                            <option value='' selected disabled>Select ownership</option>
                        </select>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <label class='input-group-text' style='min-width:11em' for='new-location-sap'>SAP Location</label>
                        <select class='form-control' id='new-location-sap' name='sap_location_id' required>
                            <option value='' selected disabled>Select SAP Location</option>
                        </select>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <label class='input-group-text' style='min-width:11em' for='new-location-name'>Location</label>
                        <input class='form-control' id='new-location-name' name='physical_location' maxlength='160' required autocomplete='off'>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <label class='input-group-text' style='min-width:11em' for='new-sub-locations'>Sub-locations</label>
                        <textarea class='form-control' id='new-sub-locations' name='sub_locations' rows='4' placeholder='Optional; separate names with commas or new lines, eg.
Sub1, Sub2
Sub3, Sub4'></textarea>
                    </div>
                  </div>
                </form>`,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Create`,
        allowOutsideClick: false,
        didOpen: function () {
            const form = document.getElementById("new_location_form");
            form.action = button.attr("data-create-url");
            $("<input>", { type: "hidden", name: "csrfmiddlewaretoken" }).val(button.attr("data-csrf-token")).appendTo(form);

            const $department = $("#new-location-department");
            const $sap = $("#new-location-sap");
            departments.forEach(function (department, index) {
                $department.append(new Option(department || "(Unspecified)", String(index)));
            });
            $department.on("change", function () {
                const department = departments[Number(this.value)];
                $sap.empty().append(new Option("Select SAP Location", "", true, true));
                $sap.find("option").first().prop("disabled", true);
                sap_locations.filter((item) => item.department === department).forEach((item) => $sap.append(new Option(item.code, item.id)));
            });
        },
        preConfirm: function () {
            const form = document.getElementById("new_location_form");
            if (!form.reportValidity()) {
                return false;
            }
            Swal.getConfirmButton().disabled = true;
            form.submit();
            return false;
        },
    });
}
