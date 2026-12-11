"use strict";

function generate_random_password() {
    const password = generate_password_string();
    const popup = Swal.getPopup();
    popup.querySelector("#new-password").value = password;
    popup.querySelectorAll(".toggle-password").forEach((button) => {
        const input = popup.querySelector("#" + button.dataset.target);
        if (input.type === "password") {
            button.click();
        }
    });
}

function create_user() {
    const locations = JSON.parse(document.getElementById("create-user-sap-locations").textContent);
    Swal.fire({
        title: "New User",
        html: document.getElementById("create-user-template").innerHTML,
        showCancelButton: true,
        confirmButtonColor: "#3085d6",
        cancelButtonColor: "#d33",
        confirmButtonText: "Create",
        allowOutsideClick: () => !Swal.isLoading(),
        allowEscapeKey: () => !Swal.isLoading(),
        showLoaderOnConfirm: true,
        didOpen: function () {
            const form = document.getElementById("create-user-form");
            const role = form.elements.role;
            const plant = form.elements.plant;
            const department = form.elements.department;
            const sap = form.elements.sap_location;

            form.querySelectorAll(".toggle-password").forEach(function (button) {
                button.addEventListener("click", function () {
                    const input = document.getElementById(button.dataset.target);
                    input.type = input.type === "password" ? "text" : "password";
                    button.querySelector("i").classList.toggle("fa-eye");
                    button.querySelector("i").classList.toggle("fa-eye-slash");
                });
            });

            form.addEventListener("submit", function (event) {
                event.preventDefault();
                if (!Swal.isLoading()) Swal.clickConfirm();
            });

            function updateLocations() {
                sap.replaceChildren(new Option("-- All --", ""));
                locations
                    .filter((item) => item.plant__code === plant.value && item.department === department.value && department.value)
                    .forEach((item) => sap.add(new Option(`${plant.value} / ${item.code}`, item.code)));
            }

            function updateDepartments() {
                department.replaceChildren(new Option("-- All --", ""));
                const departments = new Set(locations.filter((item) => item.plant__code === plant.value && item.department).map((item) => item.department));
                departments.forEach((value) => department.add(new Option(`${plant.value} / ${value}`, value)));
                updateLocations();
            }

            role.addEventListener("change", function () {
                const hasRole = Boolean(role.value);
                const globalAdmin = role.value === "Global Admin";
                const scoped = hasRole && !globalAdmin;
                plant.disabled = !scoped;
                plant.required = scoped;
                department.disabled = !scoped;
                sap.disabled = !scoped;
                if (!scoped) {
                    plant.value = "";
                    updateDepartments();
                }
                plant.options[0].textContent = globalAdmin ? "Not needed" : "-- Select Plant --";
                department.options[0].textContent = globalAdmin ? "Not needed" : "-- All --";
                sap.options[0].textContent = globalAdmin ? "Not needed" : "-- All --";
            });
            plant.addEventListener("change", updateDepartments);
            department.addEventListener("change", updateLocations);
        },
        preConfirm: function () {
            const form = document.getElementById("create-user-form");
            if (!form.reportValidity()) return false;
            return $.ajax({
                url: form.action,
                method: "POST",
                data: $(form).serialize(),
            }).then(
                function (response) {
                    if (!response || response.status !== "success") {
                        Swal.showValidationMessage("Unable to create the user.");
                        Swal.getValidationMessage().textContent = (response && response.msg) || "Unable to create the user.";
                        return false;
                    }
                    return response;
                },
                function () {
                    Swal.showValidationMessage("Connection error. Please try again.");
                    return false;
                },
            );
        },
    }).then(function (result) {
        if (result.isConfirmed) {
            show_json_message("success", result.value.msg);
            setTimeout(function () {
                location.reload();
            }, 1000);
        }
    });
}
