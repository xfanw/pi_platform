"use strict";

function show_comments(part_number, selectedIndex = 0) {
    $.ajax({
        url: "/variance/get_comment",
        data: {
            part_number: part_number,
        },
        success: function (response) {
            if (response.status !== "success") {
                show_top_right_error(response.status || "error", response.msg || "Unable to load comments.");
                return;
            } else {
                const escapeHtml = (value) =>
                    String(value == null ? "" : value).replace(
                        /[&<>"']/g,
                        (character) =>
                            ({
                                "&": "&amp;",
                                "<": "&lt;",
                                ">": "&gt;",
                                '"': "&quot;",
                                "'": "&#39;",
                            })[character],
                    );
                const reviewRows = Array.isArray(response.review_rows) ? response.review_rows : [];
                const csrfInput = document.querySelector("#live-comment-csrf [name=csrfmiddlewaretoken]");
                const canComment = Boolean(response.can_comment && csrfInput);
                const statusClasses = {
                    Posted: "posted",
                    "To Post": "to-post",
                    "Not Post": "not-post",
                    "Closed Resolved": "settled",
                };
                let html_text = "<div class='text-sm mut mb-2'>Only SAP Locations with a <b class='text-danger fw-bold'>non-zero</b> Live Variance are listed.</div>";
                html_text += `<div class='input-group'>
                <div class='input-group-text' style='width: 11em;'>SAP Location</div>
                <select class='form-select sap-location-select'>`;
                for (let i = 0; i < reviewRows.length; i++) {
                    html_text += `<option value="${i}">${escapeHtml(reviewRows[i].sap_code)}</option>`;
                }
                html_text += `</select></div>`;

                html_text += `<br>`;
                for (let i = 0; i < reviewRows.length; i++) {
                    let row = reviewRows[i];
                    let status = row.status || "Needs Review";
                    let statusClass = statusClasses[status] || "review";
                    let resolution = row.resolution || {};
                    html_text += `<div class="location-panel" data-location-panel="${i}" style="display:${i === 0 ? "" : "none"}">
                    <table class="table">
                    <thead>
                      <tr>
                        <th>SAP Location</th>
                        <th>Variance Qty</th>
                        <th>Variance Value</th>
                        <th>Status</th>
                        <th>SAP Doc</th>
                      </tr>
                    </thead>
                    <tbody>
                      <tr>
                        <td class='text-center'>${escapeHtml(row.sap_code)}</td>
                        <td class='text-center ${row.variance_quantity < 0 ? "neg" : row.variance_quantity > 0 ? "pos" : ""}'>${escapeHtml(row.variance_quantity)}</td>
                        <td class='text-center ${row.variance_value < 0 ? "neg" : row.variance_value > 0 ? "pos" : ""}'>${row.sap_inventory === "CONSIGNED" ? "—" : "$" + escapeHtml(row.variance_value)}</td>
                        <td class='text-center resolution-chip ${statusClass}'>${escapeHtml(status)}</td>
                        <td class='text-center'>${escapeHtml(resolution.sap_document_number || "-- --")}</td>
                      </tr>
                    </tbody>
                    </table>
                    `;
                    if (resolution.created_at) {
                        html_text += `<div class="variance-current-reason"><b>Decision note</b><span>${escapeHtml(resolution.reason)} by ${escapeHtml(resolution.created_by)} at ${escapeHtml(resolution.created_at)}</span></div>`;
                    }

                    html_text += `<div class="variance-thread">
                    <div class="variance-thread-title">Comment thread</div>`;
                    if (Array.isArray(row.comments) && row.comments.length > 0) {
                        for (let comment of row.comments) {
                            html_text += `<div class="variance-comment">
                      <div><span>${escapeHtml(comment.created_by)} at ${escapeHtml(comment.created_at)}</span></div>
                      <h5 class='text-start'>${escapeHtml(comment.body)}</h5>
                    </div>`;
                        }
                    } else {
                        html_text += `<p class="mut">No comments yet.</p>`;
                    }
                    if (canComment) {
                        html_text += `<div class="input-group mt-2">
                        <input type="text" class="form-control live-comment-input" maxlength="2000" placeholder="Add evidence, explanation or follow-up">
                        <button type="button" class="btn btn-sm btn-outline-primary live-comment-add" data-variance-id="${escapeHtml(row.variance_id)}">Add Comment</button>
                        </div>`;
                    }
                    html_text += `</div></div>`;
                }

                Swal.fire({
                    title: `Live Comments - ${escapeHtml(part_number)}`,
                    html: html_text,
                    confirmButtonColor: "#3085d6",
                    confirmButtonText: `OK`,
                    width: "40%",
                    didOpen: () => {
                        const popup = Swal.getPopup();
                        const locationSelect = popup.querySelector(".sap-location-select");
                        if (!locationSelect) {
                            return;
                        }
                        const locationPanels = popup.querySelectorAll("[data-location-panel]");
                        const showSelectedLocation = () => {
                            locationPanels.forEach((panel) => {
                                panel.style.display = panel.dataset.locationPanel === locationSelect.value ? "" : "none";
                            });
                        };
                        locationSelect.addEventListener("change", showSelectedLocation);
                        if (selectedIndex < reviewRows.length) {
                            locationSelect.value = String(selectedIndex);
                        }
                        showSelectedLocation();

                        popup.querySelectorAll(".live-comment-add").forEach((button) => {
                            button.addEventListener("click", () => {
                                const input = button.parentElement.querySelector(".live-comment-input");
                                const comment = input.value.trim();
                                if (!comment) {
                                    show_top_right_error("error", "Comment cannot be empty.");
                                    return;
                                }
                                button.disabled = true;
                                $.ajax({
                                    url: "/variance/add_live_comment",
                                    method: "POST",
                                    data: {
                                        variance_id: button.dataset.varianceId,
                                        comment: comment,
                                        csrfmiddlewaretoken: csrfInput ? csrfInput.value : "",
                                    },
                                    success: function (addResponse) {
                                        if (addResponse.status !== "success") {
                                            button.disabled = false;
                                            show_top_right_error(addResponse.status || "error", addResponse.msg || "Unable to add comment.");
                                            return;
                                        }
                                        show_comments(part_number, Number(locationSelect.value));
                                    },
                                    error: function () {
                                        button.disabled = false;
                                        show_json_message("error", "Connection Error.");
                                    },
                                });
                            });
                        });
                    },
                }).then(function (result) {
                    if (result.isConfirmed) {
                    }
                }); // end swal
            }
        },
        error: function () {
            show_json_message("error", "Connection Error.");
        },
    }); // end ajax
}

function filter_by_department(department) {
    const $sapLocationSelect = $('select[name="sap_location"]');
    const allOptions = $sapLocationSelect.find("option");

    // Show all options first
    allOptions.show();

    if (department === "") {
        // Show all SAP locations when "All" is selected
        return;
    }

    // Hide options that don't match the selected department
    allOptions.each(function () {
        const $option = $(this);
        const value = $option.val();

        // Keep the "All" option visible
        if (value === "") {
            return;
        }

        // Check if this option belongs to the selected department
        const optionText = $option.text(); // Format: "CODE · DEPARTMENT"
        const parts = optionText.split(" · ");
        const optionDepartment = parts.length > 1 ? parts[1].trim() : "";

        if (optionDepartment !== department) {
            $option.hide();
        }
    });

    // Reset SAP location selection if current selection is hidden
    const $selectedOption = $sapLocationSelect.find("option:selected");
    if ($selectedOption.is(":hidden")) {
        $sapLocationSelect.val("");
    }
}
