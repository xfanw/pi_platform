"use strict";

function approve_audit_correction(correction_id) {
    Swal.fire({
        title: "Approve Audit Correction?",
        icon: "warning",
        html: `Approve this correction will change corresponding <br><b class='text-danger'>count records</b> and <b class='text-danger'>variance values</b>.<br>
        <form method="get" action="/audit/audit_accept/${correction_id}" id="approve-form">
        <div class="col-md-12 text-start mt-2">
        <label>Comments / Reason for approval <span class='mut'>(optional)</span></label>
        <textarea name="review_comment" class="form-control" placeholder="Comment is optional"></textarea>
        </div>
        </form>
        `,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Yes, Approve & Apply the changes!`,
        allowOutsideClick: false,
    }).then((result) => {
        if (result.isConfirmed) {
            $("#approve-form").submit();
        }
    });
}

function reject_audit_correction(correction_id) {
    Swal.fire({
        title: "Reject Audit Correction?",
        icon: "warning",
        html: `Rejecting this correction will not affect corresponding count records.<br>
        <form method="get" action="/audit/audit_reject/${correction_id}" id="reject-form">
        <div class="col-md-12 text-start mt-2">
        <label>Comments / Reason for rejection</label>
        <textarea name="review_comment" class="form-control" placeholder="Enter your comments here"></textarea>
        </div>
        </form>
        `,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: `Yes, Reject it!`,
        allowOutsideClick: false,
    }).then((result) => {
        if (result.isConfirmed) {
            $("#reject-form").submit();
        }
    });
}
