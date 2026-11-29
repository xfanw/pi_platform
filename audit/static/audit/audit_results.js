"use strict";

function handle_error(item_id, part_number, qty) {
    let html_text = `<form id='audit_error_form' action='/audit/audit_result_error/${item_id}'>
                  <div class='row col-md-12'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Part Number</div>
                        <input class='form-control' value="${part_number}" disabled>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Count Qty</div>
                        <input class='form-control' value="${qty}" disabled>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Error Type</div>
                        <select class='form-control' name='error_type' required onchange="handle_error_fields(this.value)">
                            <option value="" disabled selected>Select Error Type</option>
                            <option>Wrong Part Number</option>
                            <option>Wrong Quantity</option>
                            <option>Wrong PN and Quantity</option>
                            <option>Other</option>
                        </select>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'  id="correct_pn" style="display:none">
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Correct PN</div>
                        <input class='form-control' name="corrected_part_number" autocomplete="off">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2' id="correct_count" style="display:none">
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Correct Count</div>
                        <input class='form-control' name="corrected_count" autocomplete="off">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Comment</div>
                        <textarea class='form-control' name="comment" autocomplete="off"></textarea>
                    </div>
                  </div>
                </form>
    `;
    Swal.fire({
        title: "Part " + part_number + " has Count Issue",
        html: html_text,

        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Confirm Count Issue`,
        allowOutsideClick: false,
    }).then((result) => {
        if (result.isConfirmed) {
            $("#audit_error_form").submit();
        }
    });
}

function handle_error_fields(value) {
    if (value === "Wrong Part Number") {
        $("#correct_pn").show();
        $("#correct_count").hide();
    } else if (value === "Wrong Quantity") {
        $("#correct_pn").hide();
        $("#correct_count").show();
    } else if (value === "Wrong PN and Quantity") {
        $("#correct_pn").show();
        $("#correct_count").show();
    } else {
        $("#correct_pn").hide();
        $("#correct_count").hide();
    }
}
