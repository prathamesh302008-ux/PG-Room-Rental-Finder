# Property media inventory

Inventory scanned from every file in `media/` on 2026-12-09. SHA-256 values
are shortened to the first 16 hexadecimal characters for readability.

## Room and property photo candidates

These are valid, distinct JPEG photos found under `media/properties/`. Their
filenames indicate room or audience categories. Nine are already associated
with the current property; see the database review below for confirmed matches
and associations that need confirmation. The remaining candidate stays
unassigned until there is a matching property. Source files are preserved.

| File | Dimensions | Bytes | SHA-256 prefix |
|---|---:|---:|---|
| `properties/boys 1.jpeg` | 387 × 516 | 39,123 | `e64894571bbcf76c` |
| `properties/boys 2.jpeg` | 638 × 480 | 28,262 | `df52d00d104cb699` |
| `properties/double room 2.jpeg` | 278 × 181 | 6,311 | `5cee24faf06993a2` |
| `properties/double room.jpeg` | 678 × 452 | 22,978 | `97341f93ada19fed` |
| `properties/fourth room.jpeg` | 549 × 558 | 28,386 | `4418e10c9efb4d5c` |
| `properties/girls 1.jpeg` | 480 × 640 | 29,878 | `34e54ee859080bcd` |
| `properties/girls.jpeg` | 515 × 388 | 27,071 | `ea618db1a6f65691` |
| `properties/Room 1.jpeg` | 256 × 197 | 6,477 | `4601add59dc602a4` |
| `properties/singlee room.jpeg` | 319 × 300 | 11,984 | `02d758526c03b8d7` |
| `properties/triple room.jpeg` | 515 × 388 | 19,968 | `2167daf8bf081e10` |

No exact-content duplicates were found among these ten candidates.

## Small images already under property_images

The following 19 valid files are only 2 × 2 pixels and repeat four exact image
contents. They appear to be test fixtures/placeholders rather than usable room
photos, so they are excluded from listing galleries and the assignment tool.

| Files (relative to `media/`) | Format | Bytes | SHA-256 prefix |
|---|---|---:|---|
| `property_images/approved-cover.png`, `property_images/approved-cover_bvo3Gn1.png`, `property_images/approved-cover_yOB5zhn.png`, `property_images/approved-cover_zSCiRQ3.png`, `property_images/cover.png`, `property_images/cover_4W5c2ip.png`, `property_images/cover_7NpVcjN.png`, `property_images/cover_BUO5UIW.png`, `property_images/cover_UM1ZXa0.png`, `property_images/first.png`, `property_images/second.png` | PNG, 2 × 2 | 73 | `de33ddc09a0ba9b8` |
| `property_images/approved-room.png`, `property_images/approved-room_eHXMJEG.png` | PNG, 2 × 2 | 75 | `2ba1ef8b7b2279a6` |
| `property_images/front.jpg`, `property_images/front_1Jhfsk6.jpg`, `property_images/front_QgGOQhk.jpg` | JPEG, 2 × 2 | 633 | `b29df84ae8fbb419` |
| `property_images/room.webp`, `property_images/room_e5Gd2AW.webp`, `property_images/room_VPquC69.webp` | WEBP, 2 × 2 | 66 | `952e2f086fa15385` |

## Database image references

The local database has one current-format property (`Boys Pg`, pending
approval), owned by a verified Owner. Nine property-photo records are attached.
Two photos (`boys 1.jpeg` and `boys 2.jpeg`) match the property's name and
audience. Seven existing associations need review because their filenames
conflict with the listing's single-room/boys classification or do not establish
a match. They were preserved rather than silently removed or reassigned.

The remaining valid candidate, `properties/girls 1.jpeg`, has no matching
current property and was left unassigned. The 19 tiny images above are
placeholders, not usable room photos. The listing's district and verified
amenity information are unavailable; the district field is now supported but
was intentionally left blank. The listing remains pending Admin approval.

Run `python manage.py setup_pg_platform` to repeat the backed-up inventory.
It reports verified matches and unresolved records, keeps originals, and
does not approve listings or fabricate data.

The preserved legacy tables contain nine property records and three image
references for the pending legacy property `private_Room`. None of the
referenced files were present anywhere under `media/` during the scan:

| Legacy property | Referenced file | On disk |
|---|---|---|
| `private_Room` (legacy property 9, pending) | `properties/WhatsApp_Image_2026-09-19_at_5.34.04_PM.jpeg` | Missing |
| `private_Room` (legacy property 9, pending) | `properties/WhatsApp_Image_2026-09-19_at_5.34.04_PM_1.jpeg` | Missing |
| `private_Room` (legacy property 9, pending) | `properties/WhatsApp_Image_2026-09-19_at_5.34.04_PM_2.jpeg` | Missing |

These legacy listings have unresolved Owner mappings and were not migrated or
made public. The setup command preserved the nine legacy properties and their
three image references. Public pages continue to show only approved, available
current-format properties and use the neutral “No property photo” fallback
when a photo is genuinely unavailable. Admins can review and explicitly
associate ambiguous photos; restore missing legacy files from backup before
attempting to recover those three legacy photos.
