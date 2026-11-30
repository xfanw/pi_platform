"use strict";

function approve_audit_correction() {
    Swal.fire({
        title: "Approve Audit Correction?",
        icon: "warning",
        html: "Approve this correction will change corresponding <br><b class='text-danger'>count records</b> and <b class='text-danger'>variance values</b>.",
        showCancelButton: true,
        confirmButtonText: "Yes, Approve & Apply the changes!",
        cancelButtonText: "Cancel",
    }).then((result) => {
        if (result.isConfirmed) {
            // Perform the approval action here
        }
    });
}

function reject_audit_correction() {
    Swal.fire({
        title: "Reject Audit Correction?",
        icon: "warning",
        text: "Rejecting this correction will not affect corresponding count records.",
        showCancelButton: true,
        confirmButtonText: "Yes, reject it!",
        cancelButtonText: "Cancel",
    }).then((result) => {
        if (result.isConfirmed) {
            // Perform the approval action here
        }
    });
}
