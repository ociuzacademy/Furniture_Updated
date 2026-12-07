"""
Product search for FurniHub: text search, image (visual) search and
search-as-you-type suggestions, shared by the sale, rental and global
search pages.
"""
import base64
import io

from django.db.models import Q
from django.urls import reverse
from PIL import Image, UnidentifiedImageError

from .ai_search import get_image_embedding, similarity
from .models import Category, Furniture, RentalFurniture

# CLIP image-to-image cosine similarity. Measured on this catalog:
# the same kind of item scores ~0.80–1.0, different furniture
# (bed vs sofa vs chair) ~0.70–0.78, and non-furniture well below 0.6.
CLOSE_MATCH = 0.80      # "Visually similar"
RELATED_MATCH = 0.60    # "You may also like"
MAX_IMAGE_RESULTS = 24
MAX_RELATED_RESULTS = 8
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

SORT_OPTIONS = [
    ("relevance", "Relevance"),
    ("price_asc", "Price — Low to High"),
    ("price_desc", "Price — High to Low"),
    ("newest", "Newest First"),
]

# scope -> (model, name field, detail url name, kind label)
SCOPES = {
    "sale": (Furniture, "product_name", "product_detail"),
    "rent": (RentalFurniture, "name", "product_details"),
}


# ---------------------------------------------------------------- cards
def to_card(item, score=None):
    """Normalise a Furniture / RentalFurniture row for the product grid."""
    if isinstance(item, RentalFurniture):
        name = item.name
        url = reverse("product_details", args=[item.id])
        kind = "rent"
        badge = "For Rent"
        available = item.availability and item.quantity > 0
    else:
        name = item.product_name
        url = reverse("product_detail", args=[item.id])
        kind = item.product_type or "sale"
        badge = item.get_product_type_display() and f"For {item.get_product_type_display()}"
        available = item.quantity > 0

    return {
        "id": item.id,
        "name": name,
        "price": item.price,
        "category": item.category.name if item.category_id else "",
        "description": item.description,
        "image_url": item.image.url if item.image else "",
        "url": url,
        "kind": kind,
        "badge": badge,
        "available": available,
        "score": round(score * 100) if score is not None else None,
    }


# ---------------------------------------------------------- text search
def text_search(queryset, q, name_field):
    """Every word must match the name, description or category."""
    for term in q.split():
        queryset = queryset.filter(
            Q(**{f"{name_field}__icontains": term})
            | Q(description__icontains=term)
            | Q(category__name__icontains=term)
        )
    return queryset


def relevance_key(card, q):
    """Name matches rank above description/category-only matches."""
    name = card["name"].lower()
    q = q.lower().strip()
    if name == q:
        return 0
    if name.startswith(q):
        return 1
    if q in name:
        return 2
    if all(t in name for t in q.split()):
        return 3
    return 4


def sort_cards(cards, sort, q=""):
    if sort == "price_asc":
        cards.sort(key=lambda c: c["price"])
    elif sort == "price_desc":
        cards.sort(key=lambda c: c["price"], reverse=True)
    elif sort == "newest":
        cards.sort(key=lambda c: c["id"], reverse=True)
    elif q:
        cards.sort(key=lambda c: relevance_key(c, q))
    return cards


def browse(scopes, q="", category_id=None, sort="relevance"):
    """Text search / plain listing across one or more scopes."""
    cards = []
    for scope in scopes:
        model, name_field, _ = SCOPES[scope]
        qs = model.objects.select_related("category")
        if category_id:
            qs = qs.filter(category_id=category_id)
        if q:
            qs = text_search(qs, q, name_field)
        cards += [to_card(item) for item in qs]
    return sort_cards(cards, sort, q)


# --------------------------------------------------------- image search
def load_query_image(uploaded):
    """Validate an uploaded photo. Returns (PIL image, error message)."""
    if not uploaded:
        return None, "Please choose a photo of the furniture you're looking for."
    if uploaded.size > MAX_UPLOAD_BYTES:
        return None, "Image must be 5 MB or smaller."
    try:
        Image.open(uploaded).verify()
        uploaded.seek(0)
        return Image.open(uploaded).convert("RGB"), None
    except (UnidentifiedImageError, OSError):
        return None, "That file isn't a valid image. Please upload a JPG, PNG or WEBP photo."


def thumbnail_data_url(image, size=160):
    """Small inline preview of the photo the user searched with."""
    thumb = image.copy()
    thumb.thumbnail((size, size))
    buf = io.BytesIO()
    thumb.save(buf, format="JPEG", quality=80)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()


def ensure_embedding(item):
    """
    Return the item's image embedding, computing and saving it if missing
    (products added before AI search, or whose embedding failed to save).
    """
    if item.image_embedding:
        return item.image_embedding
    if not item.image:
        return None
    try:
        with item.image.open("rb") as f:
            embedding = get_image_embedding(Image.open(f).convert("RGB"))
    except (OSError, ValueError, UnidentifiedImageError):
        return None
    item.image_embedding = embedding
    item.save(update_fields=["image_embedding"])
    return embedding


def image_search(scopes, image):
    """
    Rank products in the given scopes by visual similarity to `image`.
    Returns (close matches, related products), each best-first.
    """
    query = get_image_embedding(image)
    scored = []
    for scope in scopes:
        model = SCOPES[scope][0]
        for item in model.objects.select_related("category"):
            embedding = ensure_embedding(item)
            if not embedding or len(embedding) != len(query):
                continue
            scored.append((similarity(query, embedding), item))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    close = [to_card(i, s) for s, i in scored if s >= CLOSE_MATCH][:MAX_IMAGE_RESULTS]
    related = [
        to_card(i, s) for s, i in scored if RELATED_MATCH <= s < CLOSE_MATCH
    ][:MAX_RELATED_RESULTS]
    return close, related


# ---------------------------------------------------------- suggestions
def suggestions(q, scopes, limit=8):
    """Search-as-you-type: matching categories first, then product names."""
    q = q.strip()
    if len(q) < 2:
        return []

    out = []
    for cat in Category.objects.filter(name__icontains=q).order_by("name")[:3]:
        out.append({"label": cat.name, "type": "category", "category": cat.id})

    seen = set()
    for scope in scopes:
        model, name_field, _ = SCOPES[scope]
        names = (
            model.objects.filter(**{f"{name_field}__icontains": q})
            .values_list(name_field, flat=True)
            .order_by(name_field)
        )
        for name in names:
            key = name.lower()
            if key not in seen:
                seen.add(key)
                out.append({"label": name, "type": "product"})
            if len(out) >= limit:
                return out
    return out


# --------------------------------------------------------- page context
def search_context(request, scopes, action_url, placeholder):
    """
    Build the full template context for a search/listing page.

    GET  ?q=&category=&sort=  -> text search / browse
    POST image=<file>          -> visual search
    """
    q = request.GET.get("q", "").strip()
    sort = request.GET.get("sort", "relevance")
    if sort not in dict(SORT_OPTIONS):
        sort = "relevance"
    category_id = request.GET.get("category") or None
    if category_id and not str(category_id).isdigit():
        category_id = None

    ctx = {
        "q": q,
        "sort": sort,
        "category_id": int(category_id) if category_id else None,
        "action_url": action_url,
        "placeholder": placeholder,
        "suggest_scope": "all" if len(scopes) > 1 else scopes[0],
        "mode": "browse",
        "error": None,
        "query_image": None,
        "cards": [],
        "related_cards": [],
    }

    if request.method == "POST":
        ctx["mode"] = "image"
        image, error = load_query_image(request.FILES.get("image"))
        if error:
            ctx["error"] = error
        else:
            ctx["query_image"] = thumbnail_data_url(image)
            ctx["cards"], ctx["related_cards"] = image_search(scopes, image)
    else:
        if q:
            ctx["mode"] = "text"
        ctx["cards"] = browse(scopes, q, category_id, sort)

    # Sort tabs and category filters keep the other query params.
    def url_with(**changes):
        params = request.GET.copy()
        for key, value in changes.items():
            if value in (None, ""):
                params.pop(key, None)
            else:
                params[key] = value
        encoded = params.urlencode()
        return f"{action_url}?{encoded}" if encoded else action_url

    ctx["sort_options"] = [
        {"key": key, "label": label, "url": url_with(sort=key), "active": key == sort}
        for key, label in SORT_OPTIONS
    ]
    ctx["category_options"] = [
        {"id": None, "name": "All categories", "url": url_with(category=None),
         "active": ctx["category_id"] is None}
    ] + [
        {"id": c.id, "name": c.name, "url": url_with(category=c.id),
         "active": ctx["category_id"] == c.id}
        for c in Category.objects.order_by("name")
    ]
    ctx["active_category"] = next(
        (c["name"] for c in ctx["category_options"] if c["active"] and c["id"]), None
    )
    ctx["clear_url"] = action_url
    return ctx
