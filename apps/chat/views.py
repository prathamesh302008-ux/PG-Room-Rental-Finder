
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import render, redirect, get_object_or_404

from apps.properties.models import Property
from .models import Conversation, Message
from .forms import MessageForm


@login_required
def conversation_list(request):
    conversations = Conversation.objects.filter(
        Q(tenant=request.user) | Q(owner=request.user)
    ).select_related("tenant", "owner", "property")

    return render(
        request,
        "chat/conversation_list.html",
        {"conversations": conversations}
    )


@login_required
def start_conversation(request, property_id):
    property_obj = get_object_or_404(
        Property,
        pk=property_id,
        approval_status="APPROVED",
        is_available=True
    )

    if request.user.role != "TENANT":
        messages.error(request, "Only customers can contact property owners.")
        return redirect("properties:detail", slug=property_obj.slug)

    if property_obj.owner_id == request.user.id:
        messages.error(request, "You cannot message yourself.")
        return redirect("properties:detail", slug=property_obj.slug)

    conversation, created = Conversation.objects.get_or_create(
        tenant=request.user,
        owner=property_obj.owner,
        property=property_obj
    )

    return redirect("chat:conversation", pk=conversation.pk)


@login_required
def conversation_detail(request, pk):
    conversation = get_object_or_404(
        Conversation.objects.select_related("tenant", "owner", "property"),
        pk=pk
    )

    if request.user.id not in [
        conversation.tenant_id,
        conversation.owner_id
    ]:
        messages.error(request, "You cannot access this conversation.")
        return redirect("chat:conversation_list")

    if request.method == "POST":
        form = MessageForm(request.POST)

        if form.is_valid():
            message = form.save(commit=False)
            message.conversation = conversation
            message.sender = request.user
            message.save()

            conversation.save(update_fields=["updated_at"])

            return redirect("chat:conversation", pk=pk)
    else:
        form = MessageForm()

    conversation.messages.exclude(
        sender=request.user
    ).filter(
        is_read=False
    ).update(is_read=True)

    chat_messages = conversation.messages.select_related("sender")

    return render(
        request,
        "chat/conversation_detail.html",
        {
            "conversation": conversation,
            "chat_messages": chat_messages,
            "form": form,
        }
    )
