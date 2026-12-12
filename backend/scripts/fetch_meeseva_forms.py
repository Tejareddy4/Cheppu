"""Fetch the official MeeSeva application forms published by the Telangana MeeSeva Federation
(tgmf.in) into the service folders, so the form agent can index them and the kiosk can fill
them by voice.

Run:  .venv/Scripts/python.exe scripts/fetch_meeseva_forms.py
Idempotent: files already downloaded (non-empty, %PDF magic) are skipped.

Folder layout (a folder named after a service attaches its forms to that service; other folders
are plain form catalogs reachable by speech and on /forms):
  pension_new/forms/        Aasara old-age pension  (the Cheyutha service's own application)
  income_certificate/forms/ Income certificates     (the income service's own applications)
  caste_certificate, residence_certificate, other_certificates, birth_death, food_security_card,
  land_records, housing, scholarship, employment, police, labour  (standalone catalogs)

Deliberately NOT fetched: GHMC duplicates (urban Hyderabad; CDMA covers villages), Aadhaar and
passport annexures (hosted on uidai.gov.in / passportindia.gov.in, not local PDFs), affidavit
proforma (.doc, attachments rather than forms), citizen charter and banners.
"""
import sys
import time
from pathlib import Path

import httpx

BASE = "https://tgmf.in"
SERVICES = Path(__file__).resolve().parents[1] / "app" / "data" / "services"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Cheppu/1.0 (village kiosk form fetch)"}

# (url path on tgmf.in, folder under data/services, local file name in forms/)
FORMS = [
    # -- Aasara pensions: the pension_new (Cheyutha) service's official applications --
    ("/assets/appl-forms/meeseva/social-welfare/OldAgePensionTelugu.pdf", "pension_new", "aasara-old-age-pension-telugu.pdf"),
    ("/assets/appl-forms/meeseva/social-welfare/OldAgePensionEnglish.pdf", "pension_new", "aasara-old-age-pension-english.pdf"),
    # -- Income certificates: the income_certificate service's official applications --
    ("/assets/appl-forms/meeseva/revenue/IncomeGeneralApplicationForm.pdf", "income_certificate", "income-general.pdf"),
    ("/assets/appl-forms/meeseva/revenue/IncomeFeereimbursementApplicationForm.pdf", "income_certificate", "income-fee-reimbursement.pdf"),
    ("/assets/appl-forms/meeseva/revenue/Agriculturalincome.pdf", "income_certificate", "agricultural-income.pdf"),
    # -- Caste / community / nativity certificates --
    ("/assets/appl-forms/meeseva/revenue/applicationforIssueofcastecertificatetoBrahmincommunity.pdf", "caste_certificate", "caste-brahmin.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CommunityandDateofBirthCertificaterelatingtoScheduledCastesandBackwardClasses(II-A).pdf", "caste_certificate", "community-nativity-sc-bc2a.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CommunityandDateofBirthCertificaterelatingtoScheduledTribes(1-A).pdf", "caste_certificate", "community-nativity-st1a.pdf"),
    ("/assets/appl-forms/meeseva/revenue/OBCApplication.pdf", "caste_certificate", "obc.pdf"),
    ("/assets/appl-forms/meeseva/revenue/EBCApplication.pdf", "caste_certificate", "ebc.pdf"),
    ("/assets/appl-forms/meeseva/revenue/NativityCertificaterelatingtoScheduledTribes(1-B).pdf", "caste_certificate", "nativity-st1b.pdf"),
    ("/assets/appl-forms/meeseva/revenue/NativityCertificaterelatingtoScheduledCastesand%20BackwardClasses(II-B).pdf", "caste_certificate", "nativity-sc-bc2b.pdf"),
    ("/assets/appl-forms/meeseva/revenue/MinorityCertificate.pdf", "caste_certificate", "minority.pdf"),
    ("/assets/appl-forms/meeseva/ews/ECONOMICALLY_WEAKER_SECTIONS_APPLICATION_FORM.pdf", "caste_certificate", "ews.pdf"),
    ("/assets/appl-forms/meeseva/revenue/GapCertificateIssuedByMRO.pdf", "caste_certificate", "gap.pdf"),
    ("/assets/appl-forms/meeseva/revenue/LocalCandidateCertificate.pdf", "caste_certificate", "local-candidate.pdf"),
    ("/assets/appl-forms/meeseva/revenue/OrphanageIntegratedCertificateApplicationForm.pdf", "caste_certificate", "orphanage-integrated.pdf"),
    # -- Residence certificates --
    ("/assets/appl-forms/meeseva/revenue/ResidenceGeneralApplicationForm.pdf", "residence_certificate", "residence-general.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ResidencePassportApllication.pdf", "residence_certificate", "residence-passport.pdf"),
    # -- Other one-off certificates --
    ("/assets/appl-forms/meeseva/revenue/NoEarningMember.pdf", "other_certificates", "no-earning-member.pdf"),
    ("/assets/appl-forms/meeseva/revenue/NoPropertyCertificateApplicationForm.pdf", "other_certificates", "no-property.pdf"),
    ("/assets/appl-forms/meeseva/revenue/FAMCGOVTEmployeesapplicationForm(familymember).pdf", "other_certificates", "family-membership-govt-employees.pdf"),
    ("/assets/appl-forms/meeseva/revenue/FAMCSOCIALSECURITYapplicationForm.pdf", "other_certificates", "family-membership-social-security.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ChangeofNameApplicationForm.pdf", "other_certificates", "change-of-name.pdf"),
    ("/assets/appl-forms/meeseva/revenue/LECFormNewenglish.pdf", "other_certificates", "loan-eligibility-card-english.pdf"),
    ("/assets/appl-forms/meeseva/revenue/LECFormNewtelugu.pdf", "other_certificates", "loan-eligibility-card-telugu.pdf"),
    ("/assets/appl-forms/meeseva/gen-admn/ApplicationForm-GADAttestationforCertificatesandDocuments.pdf", "other_certificates", "gad-attestation.pdf"),
    # -- Birth and death (CDMA covers rural areas) --
    ("/assets/appl-forms/meeseva/cdma/CDMAAPPLICATIONFORBIRTHCERTIFICATE.pdf", "birth_death", "birth-certificate.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMAAPPLICATIONFORDEATHCERTIFICATE.pdf", "birth_death", "death-certificate.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMAAPPLICATIONFORchildNameinclusion-After1year.pdf", "birth_death", "child-name-inclusion-after-1yr.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMAAPPLICATIONFORchildNameinclusion-Before1year_new.pdf", "birth_death", "child-name-inclusion-before-1yr.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMABirthCorrectionsApplicationForm.pdf", "birth_death", "birth-corrections.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMADeathCorrectionsApplicationForm.pdf", "birth_death", "death-corrections.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMANonAvailabilityCertificateforBirthApplicationForm.pdf", "birth_death", "birth-non-availability.pdf"),
    ("/assets/appl-forms/meeseva/cdma/CDMANonAvailabilityCertificateforDeathApplicationForm.pdf", "birth_death", "death-non-availability.pdf"),
    ("/assets/appl-forms/meeseva/revenue/LateRegistrationofBirth.pdf", "birth_death", "late-registration-birth.pdf"),
    ("/assets/appl-forms/meeseva/revenue/LateRegistrationofdeath.pdf", "birth_death", "late-registration-death.pdf"),
    # -- Food security (ration) card --
    ("/assets/appl-forms/meeseva/civil-supplies/ApplicationforNewFoodSecurityCard-ApplicationForm.pdf", "food_security_card", "new-food-security-card.pdf"),
    ("/assets/appl-forms/meeseva/civil-supplies/CorrectionsinFoodSecurityCard%20-ApplicationForm.pdf", "food_security_card", "food-security-card-corrections.pdf"),
    ("/assets/appl-forms/meeseva/civil-supplies/FoodsecurityCardTransaferapplication.pdf", "food_security_card", "food-security-card-transfer.pdf"),
    # -- Land records and village-related revenue services --
    ("/assets/appl-forms/meeseva/revenue/CertifiedCopieIssuedbyDyTahsidhar%20ApplicationForm.pdf", "land_records", "certified-copy-dy-tahsildar.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CertifiedCopiesIssuedbyRDOApplicationForm.pdf", "land_records", "certified-copy-rdo.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CertifiedCopiesofPanchanama.pdf", "land_records", "certified-copy-panchanama.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CertifiedCopiesofProtectedTenant.pdf", "land_records", "certified-copy-protected-tenant.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CERTIFIEDCOPIESOFROMAPPLICATIONFORM.pdf", "land_records", "certified-copy-rom.pdf"),
    ("/assets/appl-forms/meeseva/revenue/CertifiedCopiesofTSLR.pdf", "land_records", "certified-copy-tslr.pdf"),
    ("/assets/appl-forms/meeseva/revenue/FMBCopy.pdf", "land_records", "fmb-copy.pdf"),
    ("/assets/appl-forms/meeseva/revenue/SubdivisionPatta.pdf", "land_records", "sub-division-patta.pdf"),
    ("/assets/appl-forms/meeseva/revenue/VillageMapCopyapplicationForm.pdf", "land_records", "village-map.pdf"),
    ("/assets/appl-forms/meeseva/revenue/F-Line.pdf", "land_records", "f-line-petition.pdf"),
    ("/assets/appl-forms/meeseva/revenue/PossessionCertificateApplicationForm.pdf", "land_records", "possession-certificate.pdf"),
    ("/assets/appl-forms/meeseva/revenue/APPEALSONDEMARCATIONAPPLICATIONFORM.pdf", "land_records", "demarcation-appeal.pdf"),
    ("/assets/appl-forms/meeseva/revenue/FormofApplicationforLandConversion.pdf", "land_records", "land-conversion.pdf"),
    ("/assets/appl-forms/meeseva/revenue/IssueofSmallandMarginalFarmersCertificate%20ApplicationForm.pdf", "land_records", "small-marginal-farmers.pdf"),
    ("/assets/appl-forms/meeseva/revenue/IssueofTONCHMapApplicationForm.pdf", "land_records", "tonch-map.pdf"),
    ("/assets/appl-forms/meeseva/revenue/PermissionforDiggingaAgriculturalwellDrinkingWaterWellApplicationForm.pdf", "land_records", "well-digging-permission.pdf"),
    ("/assets/appl-forms/meeseva/revenue/RegularisationofSadabainamas-English.pdf", "land_records", "sadabainama-english.pdf"),
    ("/assets/appl-forms/meeseva/revenue/RegularisationofSadabainamas-Telugu.pdf", "land_records", "sadabainama-telugu.pdf"),
    ("/assets/appl-forms/meeseva/revenue/AgriculturalLandValueCertificateApplicationForm.pdf", "land_records", "agricultural-land-value.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ExtractdFormsitepatta.pdf", "land_records", "extract-d-form-patta.pdf"),
    ("/assets/appl-forms/meeseva/revenue/Extractofhousesitepatta.pdf", "land_records", "extract-house-site-patta.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ExtractOfNOCUnderExplosiveActApplicationForm.pdf", "land_records", "extract-noc-explosives.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ExtractOfNOCUnderPetroleumActApplicationForm.pdf", "land_records", "extract-noc-petroleum.pdf"),
    ("/assets/appl-forms/meeseva/revenue/ExtractOfORCApplicationForm.pdf", "land_records", "extract-orc.pdf"),
    # -- Housing --
    ("/assets/appl-forms/meeseva/housing/ApplicationforGrantofDoubleBedRoomHouse-ApplicationForm.pdf", "housing", "double-bedroom-house.pdf"),
    # -- Scholarships --
    ("/assets/appl-forms/meeseva/social-welfare/PrematriculationScholarshipApplicationForm.pdf", "scholarship", "pre-matric-scholarship.pdf"),
    ("/assets/appl-forms/meeseva/social-welfare/StudentScholarshipApplicationForm_Fresh.pdf", "scholarship", "student-scholarship-fresh.pdf"),
    ("/assets/appl-forms/meeseva/social-welfare/StudentScholarshipApplicationForm_RENEWAL.pdf", "scholarship", "student-scholarship-renewal.pdf"),
    # -- Employment exchange --
    ("/assets/appl-forms/meeseva/employment/EmployementExchangeRegistration.pdf", "employment", "exchange-registration.pdf"),
    ("/assets/appl-forms/meeseva/employment/EmployementExchangeModification.pdf", "employment", "exchange-modification.pdf"),
    ("/assets/appl-forms/meeseva/employment/EmployementExchangeRenewal.pdf", "employment", "exchange-renewal.pdf"),
    # -- Police --
    ("/assets/appl-forms/meeseva/police/Certificates.pdf", "police", "police-certificates.pdf"),
    ("/assets/appl-forms/meeseva/police/FreshLicense-Renewal.pdf", "police", "police-license-renewal.pdf"),
    ("/assets/appl-forms/meeseva/police/MissingLostDocument.pdf", "police", "police-missing-lost-documents.pdf"),
    ("/assets/appl-forms/meeseva/police/PermissionForEventBadhobust.pdf", "police", "police-event-permission.pdf"),
    # -- Labour --
    ("/assets/appl-forms/meeseva/labour/IntegratedApplicationForm.pdf", "labour", "labour-integrated.pdf"),
    ("/assets/appl-forms/meeseva/labour/LabourRegistrationEstablishmentShop.pdf", "labour", "shops-establishment-registration.pdf"),
    ("/assets/appl-forms/meeseva/labour/LaborRenewalRegistrationEstablishmentCertificate.pdf", "labour", "shops-establishment-renewal.pdf"),
    ("/assets/appl-forms/meeseva/labour/NoticeOfChange.pdf", "labour", "notice-of-change.pdf"),
]


def main() -> int:
    done = skipped = failed = 0
    total_bytes = 0
    for path, folder, name in FORMS:
        out = SERVICES / folder / "forms" / name
        if out.exists() and out.stat().st_size > 0 and out.read_bytes()[:4] == b"%PDF":
            skipped += 1
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        ok, err = False, ""
        for attempt in range(3):
            try:
                with httpx.Client(headers=UA, timeout=90, follow_redirects=True) as c:
                    r = c.get(BASE + path)
                if r.status_code == 200 and r.content[:4] == b"%PDF":
                    out.write_bytes(r.content)
                    ok, total_bytes = True, total_bytes + len(r.content)
                    print(f"ok      {folder}/forms/{name}  ({len(r.content) // 1024} KB)")
                    break
                err = f"HTTP {r.status_code}" + ("" if r.content[:4] == b"%PDF" else ", not a PDF")
            except Exception as e:
                err = str(e)[:120]
            time.sleep(2 * (attempt + 1))
        if ok:
            done += 1
        else:
            failed += 1
            out.unlink(missing_ok=True)
            print(f"FAILED  {path}  ->  {err}")
    print(f"\n{done} downloaded, {skipped} already present, {failed} failed; {total_bytes // 1024} KB this run")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
