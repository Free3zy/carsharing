from django.contrib.auth import login
from django.contrib.auth.forms import UserCreationForm
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("rentals:fleet")
    form = UserCreationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        # Штатная форма хеширует пароль и не принимает признаки сотрудника.
        login(request, form.save())
        return redirect("rentals:fleet")
    return render(request, "accounts/register.html", {"form": form})
