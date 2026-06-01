"""Package/module `core.views.test`."""

obj = {
    "name": "durgadevi",
    "age": 22,
    "course": {
        "django": [3.2, 3.1, 6.0],
        "javascript": {"React": ["jsx", "Tsx"], "angular": ["google", "microsoft"]},
    },
}
print(obj["course"]["django"])
