"use strict";

function create_role() {
    Swal.fire({
        title: `Create Role`,
        html: ` <form id='new_role_form' action='/access/role_create'>
                  <div class='row col-md-12'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Role Name</div>
                        <input id="group_name"  name="group_name" maxlength="31" required autocomplete="off" placeholder="eg.Data Entry Uploader">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Role Holder</div>
                        <input name="role_holder" maxlength="63" required autocomplete="off" placeholder="eg.Data-entry operator">
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Scope</div>
                        <textarea class='form-control' rows="3" name="scope" maxlength="63" required autocomplete="off" placeholder="eg.Plant, Ownership and SAP Location"></textarea>
                    </div>
                  </div>
                  <div class='row col-md-12 mt-2'>
                    <div class='input-group'>
                        <div class='input-group-text' style='min-width:11em'>Description</div>
                        <textarea class='form-control' rows="5" name="description" maxlength="255" required autocomplete="off" placeholder="eg.Manage data entry and review"></textarea>
                    </div>
                  </div>
                </form>
              `,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Confirm`,
        allowOutsideClick: false,
    }).then(function (result) {
        if (result.isConfirmed) {
            $("#new_role_form").submit();
        }
    }); // end swal
}
