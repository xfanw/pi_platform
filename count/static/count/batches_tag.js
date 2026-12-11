"use strict";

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
            window.location.href = `/count/count_batch_revoke/${batch_id}`;
        }
    });
}

function edit_imported_record(row_id, raw_part_number, quantity, sap_location, physical_location, sub_location, tag_number) {
    Swal.fire({
        title: "Edit Imported Count",
        html: `<form id="edit_imported_record_form" action="/count/count_batch_edit_imported/${row_id}">
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_part_number" style="min-width: 10em;">P/N</label>
                    <input id="edit_part_number" class="form-control" name="part_number" maxlength="80" readonly disabled value="${raw_part_number}"></div>
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_quantity" style="min-width: 10em;">Quantity</label>
                    <input id="edit_quantity" class="form-control" name="quantity" inputmode="decimal" required value="${quantity}"></div>
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_sap_location" style="min-width: 10em;">SAP Location</label>
                    <input id="edit_sap_location" class="form-control" name="sap_location" maxlength="16" required value="${sap_location}"></div>
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_physical_location" style="min-width: 10em;">Location</label>
                    <input id="edit_physical_location" class="form-control" name="physical_location" maxlength="160" required value="${physical_location}"></div>
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_sub_location" style="min-width: 10em;">Sub Location</label>
                    <input id="edit_sub_location" class="form-control" name="sub_location" maxlength="160" value="${sub_location}"></div>
                  <div class="input-group mt-2"><label class="input-group-text" for="edit_tag_number" style="min-width: 10em;">Tag Number</label>
                    <input id="edit_tag_number" class="form-control" name="tag_number" inputmode="numeric" pattern="[0-9]*" maxlength="80" value="${tag_number}"></div>
               </form>`,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Save`,
        allowOutsideClick: false,
    }).then(function (result) {
        if (result.isConfirmed) {
            $("#edit_imported_record_form").submit();
        }
    });
}
