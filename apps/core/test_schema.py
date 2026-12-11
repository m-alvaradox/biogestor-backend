from django.contrib.staticfiles import finders
from django.test import SimpleTestCase
from django.urls import reverse
from drf_spectacular.validation import validate_schema


class OpenApiTests(SimpleTestCase):
    def test_schema_documents_version_operations_and_authentication(self):
        response = self.client.get(reverse("openapi-schema"), {"format": "json"})
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        validate_schema(schema)
        paths = schema["paths"]
        self.assertNotIn(reverse("openapi-schema"), paths)
        self.assertEqual(schema["components"]["securitySchemes"]["bearerAuth"]["scheme"], "bearer")
        for path, method in (
            ("/api/v1/auth/me/", "get"),
            ("/api/v1/datasets/", "get"),
            ("/api/v1/models/", "post"),
            ("/api/v1/catalogs/{category}/", "post"),
            ("/api/v1/datasets/{dataset_id}/versions/{dataset_version_id}/", "delete"),
            ("/api/v1/models/{model_id}/versions/{model_version_id}/", "delete"),
        ):
            with self.subTest(path=path, method=method):
                operation = paths[path][method]
                self.assertEqual(operation["security"], [{"bearerAuth": []}])
                if method == "delete":
                    self.assertNotIn("content", operation["responses"]["204"])
                    self.assertIn(
                        "application/problem+json", operation["responses"]["409"]["content"]
                    )

        self.assertIn("503", paths[reverse("health-database")]["get"]["responses"])
        for name in ("login", "refresh", "logout"):
            operation = paths[reverse(f"auth-{name}")]["post"]
            self.assertEqual(operation["security"], [{}])
            self.assertIn(
                ("X-XSRF-TOKEN", "header", True),
                {(p["name"], p["in"], p["required"]) for p in operation["parameters"]},
            )
            self.assertEqual("requestBody" in operation, name == "login")

    def test_swagger_ui_uses_local_assets_and_the_openapi_endpoint(self):
        url = reverse("swagger-ui")
        response = self.client.get(url)
        self.assertContains(response, "swagger-ui-bundle.js")
        self.assertContains(response, "drf_spectacular_sidecar")
        self.assertIsNotNone(
            finders.find("drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js")
        )
        initialization = self.client.get(url, {"script": ""})
        self.assertContains(initialization, reverse("openapi-schema"))
        self.assertContains(initialization, '"persistAuthorization": false')
