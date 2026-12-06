"use strict";

$(function () {
    $("#sys_setting_header").click();
});

function edit_var(var_name) {
    hide_json_message();
    $("#value_" + var_name).removeAttr("disabled");
}

function save_var(var_name) {
    hide_json_message();

    let var_value_obj = $("#value_" + var_name);

    if (var_value_obj.attr("disabled")) {
        show_json_message("error", "Edit value before save. ");
        return;
    }
    let var_value = var_value_obj.val();
    show_loader();
    $.ajax({
        url: "/admin_control/change_system_settings",
        type: "GET",
        dataType: "json",
        data: {
            var_name: var_name,
            var_value: var_value,
        },
        success: function (response) {
            hide_loader();
            show_json_message(response.status, response.msg);

            if (response.status === "success") {
                var_value_obj.attr("disabled", "true");
            }
        },
        error: function () {
            hide_loader();
            show_json_message("error", "Connection Error.");
        },
    }); // end ajax
}
