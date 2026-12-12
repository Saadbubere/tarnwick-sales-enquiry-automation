"""Realistic SYNTHETIC sample data. All people, companies and addresses are fictional.
Phone numbers use Ofcom's drama ranges (0113 496 0xxx, 07700 900xxx)."""
from __future__ import annotations

import random
from datetime import datetime, timedelta

from .models import Channel, InboundMessage, utcnow

# ----------------------------------------------------------------- mock JMS customers
JMS_CUSTOMERS = [
    {"id": "CUST-1001", "name": "Priya Shah", "company": "Rowanfield Property Management Ltd",
     "email": "priya.shah@rowanfield-pm.co.uk", "phone": "0113 496 0101",
     "sites": [{"id": "SITE-2001", "address": "Rowanfield House, 12 Park Square, Leeds", "postcode": "LS1 2NE"},
               {"id": "SITE-2002", "address": "Unit 4 Thorp Arch Estate, Wetherby", "postcode": "LS23 7FZ"}]},
    {"id": "CUST-1002", "name": "Gareth Lowe", "company": "Calderbrook Logistics Ltd",
     "email": "g.lowe@calderbrook-logistics.co.uk", "phone": "01924 496 012",
     "sites": [{"id": "SITE-2003", "address": "Calderbrook Park, Denby Dale Road, Wakefield", "postcode": "WF2 7AA"}]},
    {"id": "CUST-1003", "name": "Dan Foster", "company": "Kirkgate Brewing Company Ltd",
     "email": "dan@kirkgatebrewing.co.uk", "phone": "0113 496 0133",
     "sites": [{"id": "SITE-2004", "address": "Arch 7, Kirkgate Yard, Leeds", "postcode": "LS2 7DJ"}]},
    {"id": "CUST-1004", "name": "Lucy Hartley", "company": "Hartley Fitness Studios Ltd",
     "email": "lucy@hartleyfitness.co.uk", "phone": "07700 900141",
     "sites": [{"id": "SITE-2005", "address": "18 Otley Road, Headingley, Leeds", "postcode": "LS6 3AA"}]},
    {"id": "CUST-1005", "name": "Martin Cole", "company": "Moorfield Care Homes Ltd",
     "email": "m.cole@moorfieldcare.co.uk", "phone": "01423 496 055",
     "sites": [{"id": "SITE-2006", "address": "Moorfield Lodge, Harrogate", "postcode": "HG2 0AB"}]},
    {"id": "CUST-1006", "name": "Anita Kaur", "company": "Pennine Print Works Ltd",
     "email": "anita@pennineprintworks.co.uk", "phone": "01274 496 066",
     "sites": [{"id": "SITE-2007", "address": "Mill Lane, Bradford", "postcode": "BD4 8QJ"}]},
    {"id": "CUST-1007", "name": "Rev. Simon Ash", "company": "St Aidan's Community Hall Trust",
     "email": "office@staidanshall.org.uk", "phone": "0113 496 0177",
     "sites": [{"id": "SITE-2008", "address": "St Aidan's Hall, Roundhay Road, Leeds", "postcode": "LS8 5AN"}]},
]

# ----------------------------------------------------------------- genuine & service emails
GENUINE_EMAILS: list[dict] = [
    dict(key="ac_office", sender_name="Sarah Bennett", sender_email="sarah.bennett@northgate-accountants.co.uk",
         subject="Air conditioning for our office - quotation request",
         body="""Hello,

We are looking to install air conditioning in our second-floor office at 21 Wellington Street, Leeds LS1 4DL.
The office is around 250 sq m with 30 staff and currently has no cooling, only the existing radiators.
Our budget for the project is around £18,000.

We would ideally like this done by the end of May. I am available for a site visit on weekday mornings.
Photos of the space are attached.

Kind regards,
Sarah Bennett
Office Manager, Northgate Accountants Ltd
0113 496 0201""", attachments=["office_photo_1.jpg", "office_photo_2.jpg"]),
    dict(key="heating_warehouse", sender_name="Phil Ogden", sender_email="phil.ogden@ogdenfreight.co.uk",
         subject="Warehouse heating replacement",
         body="""Hi,

Our warehouse at Unit 9, Normanton Industrial Estate, Wakefield WF6 1TN is heated by three old gas warm air heaters
that are now unreliable. We'd like to replace them with a more efficient heating system.
We have set aside approximately £30,000 for the work.

Timescale: ideally before winter. Access is available any weekday.

Thanks,
Phil Ogden
Ogden Freight Ltd
07700 900211"""),
    dict(key="large_hv", sender_name="Helen Price", sender_email="hprice@castlegatedevelopments.co.uk",
         subject="New build office - heating and ventilation package",
         body="""Good afternoon,

Castlegate Developments Ltd is building a four-storey office block at Canal Road, Bradford BD1 4SJ.
We are seeking an M&E contractor for the heating and ventilation package (LTHW heating, AHU and MVHR).
The package value is estimated at £250,000 by our QS.

Drawings are attached. We would like to appoint by Q3. Happy to arrange a site visit on Tuesdays or Thursdays.

Regards,
Helen Price
Project Manager
01274 496 0301""", attachments=["CDL-M&E-drawings.pdf"]),
    dict(key="small_works", sender_name="Marco Russo", sender_email="marco@trattoriarusso.co.uk",
         subject="Kitchen extract fan replacement",
         body="""Hello,

The extract fan on our restaurant kitchen canopy is very noisy and needs replacing.
The restaurant is Trattoria Russo, 14 Parliament Street, Harrogate HG1 2QY.
Budget is no more than £3,000. We are closed on Mondays so that would be the best day for a site visit.

Grazie,
Marco Russo
01423 496 0401"""),
    dict(key="multi_service", sender_name="Andrew Doyle", sender_email="bursar@fulfordgreenacademy.org.uk",
         subject="School heating upgrade and air conditioning for IT suite",
         body="""Dear Sir/Madam,

Fulford Green Academy, Heslington Lane, York YO10 4HJ is planning summer works.
We need our boiler and heating system upgraded and air conditioning installed in two IT suites.
We do not yet have a budget figure. Works must be carried out during the summer holidays.

Andrew Doyle
School Business Manager
01904 496 0501"""),
    dict(key="unknown_value_ac", sender_name="Dr Leila Ahmed", sender_email="leila.ahmed@greenhead-dental.co.uk",
         subject="Air conditioning enquiry",
         body="""Hi,

We are a dental practice in Huddersfield and the treatment rooms get very hot in summer.
Could you advise on air conditioning options for four surgeries?

Thanks,
Leila Ahmed
Greenhead Dental Practice"""),
    dict(key="out_of_area", sender_name="James Whitfield", sender_email="j.whitfield@citymarkets-fin.co.uk",
         subject="Comfort cooling for London office",
         body="""Hello,

We need comfort cooling installed across our office at 40 Bishopsgate, London EC2N 4AH.
Budget around £60,000, timescale by September.

Regards,
James Whitfield
City Markets Finance Ltd
020 7946 0601"""),
    dict(key="emergency_noncustomer", sender_name="Kelly Marsh", sender_email="kelly.marsh@beestonmotors.co.uk",
         subject="URGENT - boiler broken down, no heating",
         body="""Hi,

Our boiler has broken down this morning and we have no heating in the showroom or offices.
We are not a current customer but need someone urgently.
Beeston Motors, 220 Dewsbury Road, Leeds LS11 6HQ.

Kelly Marsh
07700 900711"""),
    dict(key="possible_dup_customer", sender_name="Dan F", sender_email="kirkgatebrew.events@gmail.com",
         subject="Cooling for our new taproom",
         body="""Hi there,

We're opening a second taproom and need air conditioning installed before the summer.
Site is Unit 3, Bramley Road, Leeds LS13 2AB. Budget roughly £9,500.

Cheers,
Dan
Kirkgate Brewing Co
0113 496 0133"""),
    dict(key="borderline", sender_name="Ruth Kendall", sender_email="ruth@seafronthotel-scarborough.co.uk",
         subject="Hotel ventilation upgrade",
         body="""Dear Tarnwick,

We would like a ventilation upgrade for the function room at our hotel.
The Seafront Hotel, Foreshore Road, Scarborough, YO11 1PB. Our budget is £22,000.
We'd like the work completed in the new year. Site visit any afternoon.

Ruth Kendall
General Manager
01723 496 0901"""),
    dict(key="existing_new_site", sender_name="Lucy Hartley", sender_email="lucy@hartleyfitness.co.uk",
         subject="Second studio - air con",
         body="""Hi,

We're opening a second Hartley Fitness studio at 5 Town Street, Horsforth, Leeds LS18 4RJ and need air conditioning
for the main studio floor. Budget is £12,000 and we'd like it in by July. Available most mornings for a visit.

Thanks,
Lucy
07700 900141"""),
]

GENUINE_EMAILS.append(
    dict(key="ventilation_gym", sender_name="Chris Novak", sender_email="chris@ironworksgym-leeds.co.uk",
         subject="Gym ventilation upgrade",
         body="""Hello,

We run Ironworks Gym at Unit 2, Hunslet Trading Estate, Leeds LS10 1QN. The main gym floor gets stuffy and we need
a proper mechanical ventilation system with fresh air supply and extract. Our budget is £9,500.

We'd like it done within 8 weeks. Site visit any weekday after 10am.

Thanks,
Chris Novak
Ironworks Gym Ltd
07700 900321"""))

# Messages waiting in the (mock) shared mailbox, not yet processed - used on the Inbox page.
NEW_ARRIVALS: list[dict] = [
    dict(sender_name="Hannah Lee", sender_email="hannah.lee@leeoptometrists.example",
         subject="Heating for our practice",
         body="""Hi,

Our optometry practice in Wakefield needs a new heating system - the old boiler is 20 years old.
Could someone get in touch?

Hannah Lee
Lee Optometrists Ltd
01924 496 0777"""),
    dict(sender_name="Coolflow Distribution", sender_email="sales@coolflow-distribution.example",
         subject="Summer promotion on split systems",
         body="Special offer for installers: 10% off split systems with discount code SUMMER10. Unsubscribe here."),
    dict(sender_name="Lucy Hartley", sender_email="lucy@hartleyfitness.co.uk",
         subject="Studio unit not cooling",
         body="""Hi,

The air conditioning unit you installed at our Headingley studio is not cooling and is showing a fault light.
Please can someone come out to repair it?

Lucy Hartley
Hartley Fitness Studios Ltd"""),
]

SERVICE_EMAILS: list[dict] = [
    dict(key="service_existing", sender_name="Priya Shah", sender_email="priya.shah@rowanfield-pm.co.uk",
         subject="Annual service due - Rowanfield House",
         body="""Hi,

The annual service for the air conditioning units you installed at Rowanfield House is due next month under
our maintenance contract (contract ref TCS-4471). Can you book in a service visit?

Thanks,
Priya Shah
Rowanfield Property Management Ltd"""),
    dict(key="repair_existing", sender_name="Tom Reed", sender_email="tom.reed@calderbrook-logistics.co.uk",
         subject="Server room unit leaking",
         body="""Morning,

The cassette unit in our server room at Calderbrook Park is leaking water and showing an error code.
Your engineers fitted it last year. Please can someone attend for a repair.

Tom Reed
Facilities, Calderbrook Logistics Ltd"""),
    dict(key="service_existing_2", sender_name="Martin Cole", sender_email="m.cole@moorfieldcare.co.uk",
         subject="Follow up on the visit last week",
         body="""Hello,

Following up on the visit last week - your engineer said a replacement part was needed for the boiler at
Moorfield Lodge. Could you let me know when the repair will be completed? Our job number is J-20931.

Martin Cole"""),
]

# ----------------------------------------------------------------- noise emails
SUPPLIER = [
    ("New VRF range now in stock - trade discount inside", "Dear valued customer,\n\nOur new product range of VRF outdoor units is now in stock at all trade counters. Download the catalogue and price list for exclusive trade discount. Unsubscribe here."),
    ("Join our CPD webinar on heat pump refrigerants", "Book your place at our free CPD webinar on R32 and R290 heat pump refrigerants. Our account manager will be in touch. Unsubscribe."),
    ("Spring promotion: 15% off split systems", "Special offer for installers: 15% off selected split systems until the end of April. Use discount code SPRING15 at the trade counter."),
    ("Introducing our ductwork fabrication service", "Hello, I wanted to introduce our company. We manufacture and distribute ductwork and fittings across the North. Can I book a demo with your buyer?"),
    ("Updated price list - April", "Please find attached our updated trade price list effective 1 April. Contact your account manager with any questions."),
    ("Visit us at the HVAC trade show", "We will be exhibiting at the trade show in Birmingham. Visit our stand for our latest product launch and exhibition offers."),
    ("Newsletter: refrigerant regulation update", "In this month's newsletter: F-gas regulation changes, new product launch news, and our latest special offer. Unsubscribe at any time."),
    ("Brochure: commercial boiler range", "Our new commercial boiler brochure is now available. We are a wholesaler and merchant supplying installers nationwide."),
    ("Tool hire offer for contractors", "Exclusive promotion for contractors: 20% off tool hire this month. Discount code TOOL20. Newsletter subscribers only."),
    ("Filter supply agreement", "Our company supplies replacement filters for AHUs and fan coils. Would you be interested in a trade price list? Our account manager can call."),
    ("Thermal imaging cameras - roadshow", "Our roadshow is coming to Leeds. See the new range of thermal imaging cameras with an exhibition-only special offer."),
    ("Insulation products - new to our range", "New to our range: pipe insulation for commercial heating. Trade discount available for account holders."),
    ("Workwear catalogue 2026", "Our 2026 workwear catalogue is out now with special offer pricing for trade accounts. Unsubscribe here."),
    ("Partner programme for installers", "Introducing our installer partner programme: we distribute heat pumps and controls. Book a demo with our account manager."),
]
TENDERS = [
    ("Tender alert: HVAC maintenance framework - Kirklees", "A new contract notice has been published on Find a Tender: HVAC maintenance framework agreement. Bid deadline 14 May."),
    ("Opportunity alert: school ventilation works", "Contracts Finder opportunity alert: invitation to tender for school ventilation works. Submission deadline in 21 days."),
    ("Invitation to tender - NHS estates heating", "You are invited to tender via our procurement portal for heating replacement works. PQQ required."),
    ("Tender: university AHU replacement", "Contract notice: AHU replacement at a university campus. ITT documents on the procurement portal."),
    ("Framework agreement opportunity", "A framework agreement for mechanical services has been published. Tender alert subscription service."),
    ("Weekly tender digest", "Your weekly tender alert: 12 new contract notices match 'heating'. Bid deadline details on the portal."),
    ("Procurement notice: council offices cooling", "Procurement notice published: invitation to tender for comfort cooling in council offices. Submission deadline 30 June."),
]
JOBS = [
    ("Application for HVAC engineer role", "Dear Hiring Manager,\n\nI am applying for the engineer position. Please find my CV attached. I have 8 years' experience as an engineer and am F-gas certified. References available."),
    ("Apprenticeship enquiry", "Hi, I am 17 and looking for an apprenticeship in heating and air conditioning. Do you have any vacancies? My CV is attached."),
    ("Estimator vacancy", "Hello, I saw your vacancy for an estimator and would like to apply for the role. Cover letter and CV attached."),
    ("Looking for work - pipefitter", "I am looking for work as a pipefitter. I have 12 years' experience as a fitter. CV attached, references available."),
    ("Speculative application", "Dear Sir/Madam, please accept my curriculum vitae for any suitable job opportunities. Cover letter attached."),
]
SPAM = [
    ("You have won!", "Congratulations, you are the lottery winner! Click here to claim your prize."),
    ("Rank on Google page 1", "We can get your website to the first page of Google. Our SEO experts guarantee results. Click here."),
    ("Your mailbox password expires today", "Your password expires today. Verify your account here to avoid losing email."),
    ("Crypto investment opportunity", "Invest in bitcoin and crypto with guaranteed returns. Limited time offer, act now."),
    ("Guest post request", "Hi, we would like to publish a guest post on your website with backlinks. What is your fee?"),
    ("Website redesign proposal", "Your website looks outdated. Our web design team offers a website redesign and social media package."),
    ("Unusual sign-in activity", "We detected an unusual sign-in to your account. Click here to verify your account."),
    ("Inheritance claim", "I am contacting you about an inheritance where you are named beneficiary. Please reply for wire transfer details."),
    ("Automatic reply: Out of office", "I am out of the office until Monday with limited access to email."),
    ("Your parcel is on its way", "Your parcel from our online store has been dispatched and will arrive tomorrow."),
    ("Team lunch Friday", "Hi all, reminder that team lunch is on Friday at 12:30. Let me know dietary needs."),
    ("Delivery failed - action required", "We could not deliver your package. Click here to reschedule. Limited time offer to avoid fees."),
    ("LinkedIn: you appeared in 9 searches", "You appeared in 9 searches this week. See who is looking at your profile."),
    ("Business energy comparison", "Cut your business energy bills! Click here for a free comparison. Act now."),
    ("Re: Re: Fwd: Christmas party photos", "Here are the photos from the Christmas party, enjoy!"),
    ("Google review request", "How did we do? Leave us a review for your recent order from our online store."),
    ("Printer toner low", "Device MFP-02 toner level is low. This is an automated message."),
    ("Microsoft 365 storage almost full", "Your mailbox storage is almost full. Click here to upgrade your account password."),
    ("Conference sponsorship", "Sponsor our business awards dinner! Packages from just a small fee. Click here."),
    ("Free gift for you", "Claim your free gift now. Click here. Limited time offer."),
    ("Car park closure notice", "The building car park will be closed on Saturday for resurfacing."),
]

# ----------------------------------------------------------------- web form & phone
WEB_FORMS: list[dict] = [
    dict(key="web_ac_band", fields={"Name": "Oliver Grant", "Company": "Grant & Webb Solicitors LLP",
         "Email": "oliver.grant@grantwebb-law.co.uk", "Phone": "0113 496 0811",
         "Site address": "3 East Parade, Leeds LS1 2AD", "Service": "Air conditioning",
         "Budget": "£5k–£25k", "Timescale": "Within 3 months",
         "Message": "Meeting rooms on the third floor overheat. Looking for air conditioning in four meeting rooms of our office. Site visit any weekday afternoon."}),
    dict(key="web_small_heating", fields={"Name": "Grace Okafor", "Company": "Little Acorns Nursery",
         "Email": "grace@littleacornsnursery.co.uk", "Phone": "01924 496 0822",
         "Site address": "Church Lane, Ossett, Wakefield WF5 9AA", "Service": "Heating",
         "Budget": "Under £5k", "Timescale": "Next month",
         "Message": "Two radiators in the nursery are cold and the heating controls need replacing. Happy to send photos."}),
    dict(key="web_vent_unknown", fields={"Name": "Sam Patel", "Company": "Patel Pharmacy Ltd",
         "Email": "sam@patelpharmacy.co.uk", "Phone": "07700 900833",
         "Site address": "88 Harehills Lane, Leeds LS8 4HS", "Service": "Ventilation", "Budget": "Not sure",
         "Timescale": "", "Message": "Our dispensary needs better ventilation. Not sure what is required."}),
    dict(key="web_duplicate", fields={"Name": "Leila Ahmed", "Company": "Greenhead Dental Practice",
         "Email": "leila.ahmed@greenhead-dental.co.uk", "Phone": "01484 496 0844",
         "Site address": "12 Greenhead Road, Huddersfield HD1 4EN", "Service": "Air conditioning",
         "Budget": "Not sure", "Timescale": "Before summer",
         "Message": "Following up my email - air conditioning for four surgeries in our dental practice."}),
]

PHONE_NOTES: list[dict] = [
    dict(key="phone_large_ac", caller="Ian Brooks", company="Brooks Cold Storage Ltd", number="07700 900911",
         note="""Caller: Ian Brooks, Brooks Cold Storage Ltd
Number: 07700 900911 (no email given)
Message: Wants air conditioning across a new 3-storey office and distribution centre at Cross Green, Leeds LS9 0PS.
Said the budget is about £120,000. Wants a call back to arrange a site visit, available Wednesdays.
Taken by: Reception (Amy)"""),
    dict(key="phone_emergency", caller="Neil Turner", company="The Fox & Hound", number="01977 496 0922",
         note="""Caller: Neil Turner, The Fox & Hound pub, Ropergate, Pontefract WF8 1LT
Number: 01977 496 0922  Email: neil@foxandhound-pontefract.co.uk
Message: Cellar cooling has stopped working, emergency, beer at risk. Not an existing customer.
Taken by: Reception (Amy)"""),
    dict(key="phone_service", caller="Anita Kaur", company="Pennine Print Works Ltd", number="01274 496 066",
         note="""Caller: Anita Kaur, Pennine Print Works Ltd (existing customer)
Number: 01274 496 066  Email: anita@pennineprintworks.co.uk
Message: Extract fan on the print floor is tripping the breaker again - wants a repair visit under their maintenance contract.
Taken by: Reception (Amy)"""),
]


def _email(d: dict, at: datetime) -> InboundMessage:
    return InboundMessage(channel=Channel.EMAIL, received_at=at, sender_name=d["sender_name"],
                          sender_email=d["sender_email"], subject=d["subject"], body=d["body"],
                          attachments=d.get("attachments", []))


NOISE_SENDERS = {
    "supplier": ["sales@coolflow-distribution.example", "marketing@heatline-supplies.example", "news@ductpro.example"],
    "tender": ["alerts@tenderwatch.example", "noreply@procurement-portal.example"],
    "job": ["j.smith.cv@gmail.com", "apprentice.hopeful@outlook.com", "estimator.applicant@hotmail.co.uk"],
    "spam": ["promo@offers-mail.example", "noreply@account-security.example", "office@tarnwick.example"],
}


def new_arrivals(now: datetime | None = None) -> list[InboundMessage]:
    now = now or utcnow()
    return [_email(d, now - timedelta(minutes=10 * (len(NEW_ARRIVALS) - i))) for i, d in enumerate(NEW_ARRIVALS)]


def build_mixed_inbox(now: datetime | None = None, seed: int = 7) -> list[InboundMessage]:
    """60 emails: 12 genuine new enquiries, 3 existing-customer service requests, 45 noise."""
    now = now or utcnow()
    rnd = random.Random(seed)
    items: list[tuple[str, dict | tuple]] = (
        [("genuine", d) for d in GENUINE_EMAILS] + [("service", d) for d in SERVICE_EMAILS]
        + [("supplier", t) for t in SUPPLIER] + [("tender", t) for t in TENDERS]
        + [("job", t) for t in JOBS] + [("spam", t) for t in SPAM]
    )
    items = items[:60]
    rnd.shuffle(items)
    start = now - timedelta(hours=9)
    step = timedelta(hours=8.5) / len(items)
    msgs = []
    for i, (kind, d) in enumerate(items):
        at = start + step * i + timedelta(seconds=rnd.randint(0, 120))
        if kind in ("genuine", "service"):
            msgs.append(_email(d, at))  # type: ignore[arg-type]
        else:
            subject, body = d  # type: ignore[misc]
            sender = rnd.choice(NOISE_SENDERS[kind])
            msgs.append(InboundMessage(channel=Channel.EMAIL, received_at=at, sender_email=sender,
                                       sender_name=sender.split("@")[0], subject=subject, body=body))
    return msgs


def web_form_message(fields: dict[str, str], at: datetime | None = None) -> InboundMessage:
    return InboundMessage(channel=Channel.WEB_FORM, received_at=at or utcnow(), sender_name=fields.get("Name"),
                          sender_email=fields.get("Email"), sender_phone=fields.get("Phone"),
                          subject=f"Website enquiry - {fields.get('Service') or 'General'}",
                          body=fields.get("Message", ""), form_fields=fields)


def phone_message(caller: str | None, number: str | None, note: str, at: datetime | None = None) -> InboundMessage:
    import re

    em = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", note)
    return InboundMessage(channel=Channel.PHONE, received_at=at or utcnow(), sender_name=caller,
                          sender_phone=number, sender_email=em.group(0) if em else None,
                          subject=f"Phone message - {caller or 'unknown caller'}", body=note)


def build_other_channels(now: datetime | None = None) -> list[InboundMessage]:
    now = now or utcnow()
    out = []
    for i, f in enumerate(WEB_FORMS):
        out.append(web_form_message(f["fields"], now - timedelta(hours=7) + timedelta(minutes=95 * i)))
    for i, p in enumerate(PHONE_NOTES):
        out.append(phone_message(p["caller"], p["number"], p["note"], now - timedelta(hours=6) + timedelta(minutes=110 * i)))
    return out
