# ArteriQ Workstation 4.2 - Release Notes

FICTIONAL PRODUCT, written for a student project. Not a real product and not for clinical use.

Document number: NCI-AQ-RN-4.2-EN, revision C, covering 4.2.0 to 4.2.3.

## 1. What Is New in 4.2

### 1.1 New features
- Directory sign-in (Active Directory) with group-to-role mapping. See the User and Service Guide, section 6.2.
- Send Queue screen (Tools > Send Queue) with automatic retry every 5 minutes for 24 hours.
- Offline license activation with request and license files.
- Suggested frame for QCA (marked with a star in the frame strip).
- Help > Collect diagnostics creates a zip file without patient images.

### 1.2 Changes in behavior
- The automatic sign-out default changed from 60 to 20 minutes. Sites that want the old behavior can set it in Settings > Security.
- Reports are now sent to the PACS only after a Physician approves them. In 4.1, drafts were also sent. Sites that relied on draft sending will see fewer objects in the PACS. This is expected.
- The default DICOM listening port changed from 104 to 11112 for new installations. Upgraded systems keep their existing port.

### 1.3 Removed
- Windows 10 versions other than Enterprise LTSC 2021 are no longer supported.
- Export to CD/DVD was removed. Use export to PACS or to a USB drive.

## 2. Fixed Issues

| Version | Issue | Fix |
| --- | --- | --- |
| 4.2.1 | Worklist query failed when the patient name had non-Latin characters (AQ-108) | Character set ISO_IR 192 (UTF-8) is now supported |
| 4.2.1 | Catheter calibration was lost after the user changed frames | Calibration is now kept per run |
| 4.2.2 | Node service stopped after receiving more than 2,000 frames in one series (AQ-903) | Memory handling for large series fixed |
| 4.2.2 | Report PDF showed the wrong time zone for the procedure time | Procedure time now uses the workstation's time zone |
| 4.2.3 | Send Queue did not retry after the PACS came back online | Retry now resumes automatically |
| 4.2.3 | Directory sign-in failed for user names longer than 20 characters (AQ-604) | Long user names are now supported |

## 3. Known Issues and Workarounds

| ID | Issue | Affects | Workaround |
| --- | --- | --- | --- |
| KI-4201 | After a Windows cumulative update, the graphics driver may be replaced by a generic driver. ArteriQ then starts with AQ-909 or runs slowly. | 4.2.0 to 4.2.3 | Reinstall the graphics vendor's driver. Ask IT to block driver updates through Windows Update on cath lab workstations. |
| KI-4202 | When two users sign in to the same study on two workstations, the second user's draft can overwrite the first. | Floating licenses | Agree that one user works on a study at a time. A fix is planned for 4.3. |
| KI-4203 | LV analysis does not start for runs recorded at 7.5 frames per second or lower (AQ-405). | 4.2.0 to 4.2.3 | Record ventriculograms at 15 frames per second or higher. |
| KI-4204 | The yellow license banner can show 30 days before expiry even after the license was renewed. | Online activation | Restart ArteriQ Workstation after renewal. If the banner stays, click Help > License > Refresh. |
| KI-4205 | Some PACS systems reject reports larger than 10 MB with AQ-505. | Reports with many result images | Reduce the number of result images in the report template, or ask the PACS administrator to raise the size limit. |
| KI-4206 | After the update from 3.x, saved report templates show the old logo. | Upgrades from 3.x | Open Settings > Reports, select the template and click Reset logo. |

## 4. Upgrade Notes

- Back up the database before you update (User and Service Guide, section 9.4).
- Updates from 3.x migrate the database and can take up to 30 minutes. Do not interrupt the migration (AQ-907).
- Update on a day without scheduled procedures. Run Verification (C-ECHO) to the PACS after the update.
- Licenses from 3.x must be converted. Contact Northwind support with the license key before the update.
