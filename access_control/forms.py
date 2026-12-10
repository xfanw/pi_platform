from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from access_control.app_functions import is_global_manager, manageable_plants
from access_control.models import RoleGroup
from site_setting.models import Plant, SAPLocation


class UserCreateForm(forms.ModelForm):
    display_name = forms.CharField(max_length=150, required=False)
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        validators=[validate_password],
    )

    password_confirm = forms.CharField(
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    class Meta:
        model = User
        fields = ["username", "email"]

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("password_confirm")
        if password and confirm and password != confirm:
            self.add_error("password_confirm", "Passwords do not match.")
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["display_name"].strip()
        user.set_password(self.cleaned_data["password"])
        if commit:
            user.save()
        return user


class InitialRoleAssignmentForm(forms.Form):
    role = forms.ChoiceField()
    plant = forms.ModelChoiceField(queryset=Plant.objects.none(), to_field_name="code", required=False)
    department = forms.CharField(max_length=63, required=False)
    sap_location = forms.CharField(max_length=16, required=False)

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        roles = RoleGroup.objects.order_by("group_order").values_list("group_name", flat=True)
        if not is_global_manager(actor):
            roles = roles.exclude(group_name="Global Admin")
        self.fields["role"].choices = [("", "Select Role")] + [(role, role) for role in roles]
        self.fields["plant"].queryset = manageable_plants(actor)

    def clean(self):
        cleaned = super().clean()
        role = cleaned.get("role")
        plant = cleaned.get("plant")
        department = cleaned.get("department", "")
        sap_code = cleaned.get("sap_location", "")
        if not role:
            return cleaned
        if role == "Global Admin":
            if plant or department or sap_code:
                self.add_error("role", "Global Admin applies to all plants and cannot have a narrower scope.")
        elif not plant:
            self.add_error("plant", "Select a plant in your management scope.")
        else:
            locations = SAPLocation.objects.filter(plant=plant)
            if department and not locations.filter(department=department).exists():
                self.add_error("department", "Select an ownership available in this plant.")
            if sap_code:
                sap = locations.filter(code=sap_code, department=department).first() if department else None
                if sap is None:
                    self.add_error("sap_location", "Select a SAP Location in the chosen plant and ownership.")
                else:
                    cleaned["sap_location"] = sap

        return cleaned


class UserProfileForm(forms.ModelForm):
    display_name = forms.CharField(max_length=150, required=False)
    status = forms.ChoiceField(choices=[("active", "Active"), ("inactive", "Inactive")])

    class Meta:
        model = User
        fields = ["email"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["display_name"].initial = self.instance.get_full_name()
            self.fields["status"].initial = "active" if self.instance.is_active else "inactive"

    def save(self, commit=True):
        user = super().save(commit=False)
        user.first_name = self.cleaned_data["display_name"].strip()
        user.is_active = self.cleaned_data["status"] == "active"
        user.last_name = ""
        if commit:
            user.save(update_fields=["first_name", "last_name", "email", "is_active"])
        return user


class PasswordResetForm(forms.Form):
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
        validators=[validate_password],
    )
