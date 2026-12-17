# ArteriQ Workstation 4.2 - IT and Network Deployment Guide

FICTIONAL PRODUCT. ArteriQ Workstation and Northwind Cardio Imaging are invented for a student project (AI developers course, Hebrew University, 2026). This guide describes no real product, and it must not be used for any clinical purpose.

Document number: NCI-AQ-IT-4.2-EN, revision A, December 2026. For hospital IT, network and PACS administrators. Read it together with the User and Service Guide (NCI-AQ-UG-4.2-EN), which remains the main reference for using the software.

## 1. Scope and Responsibilities

### 1.1 Who does what
| Task | Hospital IT | Northwind support |
| --- | --- | --- |
| Windows, domain membership and Windows updates | Yes | Advises only |
| Network, firewall and switch configuration | Yes | Advises only |
| Antivirus product and its exclusions | Yes | Provides the exclusion list |
| ArteriQ installation and updates | Yes, or a certified service partner | Provides installers and release notes |
| License keys, license files and transfers | Requests them | Issues them |
| DICOM configuration on the angiography system and the PACS | Hospital PACS team or the vendor of that system | Provides the ArteriQ values |

### 1.2 What to prepare before installation day
1. A workstation that meets the hardware requirements in the User and Service Guide, chapter 3, with a separate SSD data disk for the image cache.
2. A fixed IP address for the workstation (a DHCP reservation is also accepted). DICOM peers are configured with this address, so it must not change.
3. A host name registered in DNS.
4. The AE title, IP address and port of every DICOM peer: each angiography system, the PACS, and the Modality Worklist server if one is used.
5. A network share for database backups, and a service account that can write to it (section 6.2).
6. A local administrator account for the installation.

## 2. Network Planning

### 2.1 Placement
Install the workstation on the clinical imaging network or VLAN, in the same network zone as the angiography systems and the PACS. Northwind recommends no network address translation (NAT) between the workstation and its DICOM peers: DICOM peers identify each other by IP address and AE title, and NAT makes problems hard to trace.

### 2.2 Bandwidth
A single coronary study is usually 300 MB to 1.5 GB. A 1 Gbit/s connection receives a typical study in less than a minute. On a 100 Mbit/s link the same study can take several minutes, and the Study List shows it only after the last image arrives.

### 2.3 Time synchronization
The workstation clock must be synchronized with the hospital time server (NTP), usually through the domain. Report times, the Receive Log and the diagnostics files all use the workstation clock. A clock that is several minutes off makes logs from ArteriQ, the angiography system and the PACS hard to compare.

### 2.4 Full list of connections
| Connection | Protocol and default port | Direction | Needed for |
| --- | --- | --- | --- |
| Images from angiography systems and PACS | DICOM, TCP 11112 | Inbound | Receiving studies |
| Results and reports to PACS | DICOM, PACS port (often 104 or 11112) | Outbound | Auto-send and manual send |
| Modality Worklist | DICOM, worklist server port | Outbound | Optional patient matching |
| Cloud license service | HTTPS, TCP 443 to license.northwind-cardio.example | Outbound | Online activation and license refresh |
| Directory sign-in | LDAPS, TCP 636 to the domain controllers | Outbound | Only when Directory sign-in is enabled |
| Backup share | SMB, TCP 445 to the file server | Outbound | Scheduled database backups |

Systems upgraded from 4.1 keep their existing DICOM listening port, which is often 104. Check the port in Settings > DICOM > Local node before you write firewall rules.

## 3. Firewall Configuration

### 3.1 Windows Defender Firewall on the workstation
The ArteriQ installer creates an inbound rule named "ArteriQ Node DICOM" for the listening port. If a domain group policy replaces local firewall rules, the rule is removed silently and images stop arriving with no error on the workstation. In that case, add an inbound allow rule for TCP 11112 (or the configured port) to the group policy, limited to the IP addresses of the angiography systems and the PACS.

### 3.2 Network firewalls
Allow the connections in section 2.4 between the workstation and each peer. To test a rule, run Verify from Settings > DICOM > Remote nodes (User and Service Guide, section 7.4). Verify tests only the direction from ArteriQ to the peer. To test the inbound direction, run the DICOM echo test from the angiography system or the PACS to ArteriQ.

### 3.3 Proxy servers
If outbound internet traffic must pass through a proxy, set it in Settings > Licensing > Proxy (address, port, and an optional user name). The license service does not work through a proxy that inspects HTTPS traffic. Add license.northwind-cardio.example to the proxy's inspection bypass list. When no internet access is allowed at all, use offline activation (User and Service Guide, section 5.3).

## 4. Antivirus and Endpoint Protection

### 4.1 Required exclusions
| Exclusion | Default value | Type |
| --- | --- | --- |
| Image cache folder | D:\ArteriQ\Cache | Folder |
| Database folder | C:\ProgramData\ArteriQ\Db | Folder |
| Workstation application | ArteriQ.Workstation.exe | Process |
| Node service | ArteriQ.Node.exe | Process |

Without these exclusions, real-time scanning slows image loading and can lock files, which shows as AQ-905. If the cache or database was moved to another folder during installation, exclude the folder actually used.

### 4.2 Scheduled full scans
Schedule full disk scans outside procedure hours. A full scan of a large image cache can take hours and slows the workstation while it runs, even with the exclusions in place.

### 4.3 Application control
If the hospital uses application allow-listing, allow the ArteriQ installation folder and the installer's publisher certificate (Northwind Cardio Imaging). Each ArteriQ update replaces the program files, so allow by publisher, not by file hash.

## 5. Windows Updates

### 5.1 Recommended policy
- Install Windows security updates every month, on a day without scheduled procedures.
- Do not let the workstation restart automatically during working hours. Set active hours to cover the cath lab schedule.
- Defer Windows feature updates until Northwind confirms support for the new Windows version.
- Block driver updates through Windows Update on cath lab workstations (known issue KI-4201 in the Release Notes 4.2).

### 5.2 After a Windows update
1. Start ArteriQ Workstation and open one study.
2. Check Help > About > System: the graphics driver must be the graphics vendor's driver, not a generic Microsoft display driver. A generic driver causes AQ-909 or a slow workstation.
3. Run Verify on the PACS node.
4. Check in Windows Services that ArteriQ Node is Running.

## 6. Accounts and Permissions

### 6.1 Windows accounts
ArteriQ Workstation runs under the signed-in Windows user, who needs no administrator rights for daily work. Installation and updates need a local administrator account.

### 6.2 The Node service account
By default the ArteriQ Node service runs as Local System, which cannot write to network shares. To back up the database to a network share, run the service under a domain service account:
1. Create a domain service account with a password that does not expire, or a group managed service account.
2. Give it write permission on the backup share.
3. In Windows Services > ArteriQ Node > Log On, set the account, then restart the service.

If the account's password expires or the share permissions change, the scheduled backup fails and the next start of ArteriQ shows a backup warning. Backups to a local folder are not affected.

### 6.3 Directory sign-in prerequisites
Directory sign-in (User and Service Guide, section 6.2) needs:
- The workstation joined to the domain, or able to reach the domain controllers over LDAPS (TCP 636).
- A trusted certificate on the domain controllers for LDAPS.
- One AD group for each ArteriQ role you use (for example ARTERIQ-ANALYSTS, ARTERIQ-PHYSICIANS, ARTERIQ-ADMINS), mapped in Settings > Security > Directory sign-in > Group mapping.

A user who belongs to two mapped groups gets the role with more rights. Keep at least one local Administrator account and the local emergency account, so the system can be used when the domain controllers cannot be reached (AQ-604).

## 7. Readiness Checklist

### 7.1 Before the first clinical use
1. Windows Services shows ArteriQ Node as Running and set to Automatic.
2. Help > About shows the expected version and the licensed modules.
3. Verify succeeds for every remote node.
4. A test study sent from each angiography room appears in the Study List.
5. A test report reaches the PACS and opens there.
6. The antivirus exclusions in section 4.1 are in place.
7. A manual database backup to the backup share succeeds (Settings > Storage > Back up database).
8. The local emergency account works, and its password is stored by hospital IT.

### 7.2 Information to give Northwind support after installation
- Site name and workstation serial number (Help > About).
- Workstation host name, IP address and AE title.
- The list of DICOM peers (name, AE title, IP address, port).
- Name and phone number of the hospital IT contact for the cath lab.
