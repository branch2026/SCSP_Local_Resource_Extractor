import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "source"))

from scsp_lre.core import (  # noqa: E402
    CACHE_PREFIX, CacheLocator, ResourceCatalog, build_wardrobe_lookup,
    export_entries, find_wardrobe_record, load_index, load_wardrobe,
    version_match,
)

FIX = ROOT / "tests" / "fixtures"


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.index = load_index(FIX / "mini-index.json")
        self.catalog = ResourceCatalog(self.index)

    def test_index_schema_and_file_keys(self):
        self.assertEqual(self.index["schema"], 1)
        self.assertEqual(self.index["_valid_file_keys"], 3)
        self.assertEqual(len(self.index["entries"]), 3)

    def test_resolve_wardrobe_icon_and_model(self):
        icon, reason = self.catalog.resolve("root/assetbundles/product_icon_24_0001001.png")
        self.assertIsNotNone(icon)
        self.assertEqual(reason, "exact_id")
        model, _ = self.catalog.resolve("root/assetbundles/m_dress_0128_01frlb_00.prefab")
        self.assertEqual(model["type"], "prefab")

    def test_dependency_closure(self):
        root = self.catalog.by_id["root/assetbundles/m_dress_0128_01frlb_00.prefab"]
        resolved, unresolved = self.catalog.dependency_closure([root])
        self.assertEqual(len(resolved), 2)
        self.assertFalse(unresolved)

    def test_cache_prefix_and_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "D"
            root.mkdir()
            for entry in self.index["entries"]:
                payload = (b"0123456789abcdef"[:entry["size"]])
                (root / entry["file"]).write_bytes(CACHE_PREFIX + payload)
            cache = CacheLocator(root)
            model = self.catalog.by_id["root/assetbundles/m_dress_0128_01frlb_00.prefab"]
            result = cache.locate(model)
            self.assertEqual(result.status, "cached")
            out = Path(tmp) / "out"
            manifest = export_entries(self.catalog, cache, [model], out, "test outfit")
            self.assertEqual(manifest["copied_count"], 2)
            self.assertEqual(manifest["missing_count"], 0)
            self.assertTrue(list((out / "unity").glob("*.unity3d")))
            self.assertTrue((out / "export-manifest.json").is_file())

    def test_version_match(self):
        wardrobe = load_wardrobe(FIX / "mini-wardrobe.json")
        self.assertTrue(version_match(self.index, wardrobe))
        wardrobe["resource_version"] = "20006500@old="
        self.assertFalse(version_match(self.index, wardrobe))


    def test_wardrobe_lookup_supports_string_headwear_ids(self):
        rows = [
            {"group": "dress", "id": 1001, "name": "dress"},
            {"group": "accessory", "id": "headwear-21-15400", "name": "headwear"},
            {"group": "hair", "id": "001", "name": "hair"},
        ]
        lookup = build_wardrobe_lookup(rows)
        self.assertIs(find_wardrobe_record(lookup, "dress", "1001"), rows[0])
        self.assertIs(find_wardrobe_record(lookup, "accessory", "headwear-21-15400"), rows[1])
        self.assertIs(find_wardrobe_record(lookup, "hair", 1), rows[2])
        self.assertIsNone(find_wardrobe_record(lookup, "accessory", 15400))





if __name__ == "__main__":
    unittest.main(verbosity=2)
