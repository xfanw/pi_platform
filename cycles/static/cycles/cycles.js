// This is from base.html script
// function setChecks(name, checked) {
//     document.querySelectorAll('input[name="' + name + '"]').forEach((input) => (input.checked = checked));
// }
"use strict";

function confirm_close_cycle(form) {
    Swal.fire({
        title: "Close this PI?",
        text: "Count, Audit and Variance become read-only, and unresolved Close Final lines move to Follow-up.",
        icon: "warning",
        showCancelButton: true,
        confirmButtonColor: "#d33",
        cancelButtonColor: "#3085d6",
        confirmButtonText: "Yes, close PI",
        cancelButtonText: "Cancel",
    }).then(function (result) {
        if (result.isConfirmed) {
            form.submit();
        }
    });
}

function review_cycle() {
    let pi_name = $("#cycle_name").val().trim();
    if (!pi_name) {
        show_top_right_error("Please enter a PI name.");
        return;
    }

    function selected_sap_locations() {
        return $('input[name="sap_location_ids"]:checked')
            .map(function () {
                return this.value;
            })
            .get();
    }

    var sap_locations = selected_sap_locations();

    if (sap_locations.length === 0) {
        show_top_right_error("Please select at least one SAP location.");
        return;
    }

    $.ajax({
        url: "/cycles/review_cycle",
        method: "GET",
        dataType: "json",
        traditional: true,
        data: {
            pi_name: pi_name,
            sap_location_ids: sap_locations,
        },
        success: function (response) {
            if (response.status !== "success") {
                show_top_right_error(response.msg);
                return;
            }

            var escaped_name = $("<div>").text(pi_name).html();
            Swal.fire({
                html: `
                <section class="card review-card">
                  <div class="pane-title">Confirm new PI</div>
                  <h2>${escaped_name}</h2>
                  <div class="cards review-kpis">
                    <div class="kpi"><div class="lbl">SAP Locations</div><div class="val">${response.sap_location_count}</div></div>
                    <div class="kpi"><div class="lbl">Physical Locations</div><div class="val">${response.physical_location_count}</div></div>
                    <div class="kpi"><div class="lbl">Sub-locations</div><div class="val">${response.sub_location_count}</div></div>
                  </div>
                <div><p class="mut">All active physical locations and sub-locations under the selected SAP locations will be included.</p></div>

                  <div class="flash warn"><b>Fresh PI:</b> PN List, Exclude PN List, Tag Range, SAP Book Inventory and Count Results start empty.</div>
                </section>
                `,
                showCancelButton: true,
                confirmButtonColor: "#3085d6",
                cancelButtonColor: "#d33",
                confirmButtonText: `Create`,
                allowOutsideClick: false,
                width: "700px",
            }).then(function (result) {
                if (result.isConfirmed) {
                    $("#cycle-create-form").submit();
                }
            });
        },
        error: function () {
            show_top_right_error("Unable to review the cycle. Please try again.");
        },
    });
}
