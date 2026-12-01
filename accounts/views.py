from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from rentals.access import is_employee
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods


def get_safe_next(request):
    if request.method == "POST":
        next_url = request.POST.get("next", "")
    else:
        next_url = request.GET.get("next", "")

    if next_url and url_has_allowed_host_and_scheme(
        url=next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url

    return reverse("rentals:fleet")


@require_http_methods(["GET", "POST"])
def register(request):
    next_url = get_safe_next(request)

    if request.user.is_authenticated:
        return redirect(next_url)

    form = UserCreationForm(
        request.POST if request.method == "POST" else None
    )

    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user)
        return redirect(next_url)

    return render(
        request,
        "accounts/register.html",
        {
            "form": form,
            "next": next_url,
        },
    )

class RoleLoginView(LoginView):
    template_name = "accounts/login.html"

    def get_success_url(self):
        if self.request.user.is_superuser:
            return reverse("admin:index")
        if is_employee(self.request.user):
            return reverse("rentals:staff_dashboard")
        return super().get_success_url()
