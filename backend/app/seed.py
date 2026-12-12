"""Four FICTIONAL demonstration client profiles. These companies do not exist; any
resemblance to real firms is coincidental. They are flagged is_fictional=True and
the UI labels them as demo profiles. Tender data is never seeded — it only comes
from GeM or from a user's manual import of genuine documents."""
from __future__ import annotations

from sqlalchemy import select

from .models import Client, Setting, Source
from .services.matching import DEFAULT_WEIGHTS

DEMO_CLIENTS = [
    {
        "name": "Aerovyom Unmanned Systems Pvt. Ltd.",
        "sector": "Defence / Aerospace — UAV & Counter-UAS",
        "description": "Designs and manufactures tactical and surveillance UAVs, FPV drones and drone training labs for armed forces and paramilitary users.",
        "products_services": ["Surveillance drones", "Tactical UAV", "FPV quadcopter", "Loitering munition prototypes",
                              "Drone training simulators", "Ground control station", "Anti-drone detection integration",
                              "Agricultural drones"],
        "manufacturing_capabilities": ["Composite airframe fabrication", "Flight controller integration", "EO/IR gimbal integration",
                                       "Drone assembly line (40 units/month)", "In-house flight testing range"],
        "certifications": ["ISO 9001:2015", "DGCA Type Certificate (Small category)", "DPIIT Startup Recognition", "Udyam (Small)"],
        "turnover_min_cr": 12.0, "turnover_max_cr": 18.0, "years_in_operation": 6,
        "previous_projects": ["Supplied 24 surveillance drones to Indian Army formations (2024)",
                              "Drone assembling and pilot training lab for an Army training establishment",
                              "FPV drone kits for a state police special unit", "Agricultural spraying drones for a state agriculture department"],
        "msme_status": "Small", "startup_recognised": True, "make_in_india_local_content_pct": 65,
        "geographic_coverage": ["Pan-India"], "headquarters": "Bengaluru, Karnataka",
        "preferred_contract_min_lakh": 5, "preferred_contract_max_lakh": 800,
        "technical_specializations": ["Autonomous navigation", "Swarm control", "Payload integration", "Night operations"],
        "keywords": ["drone", "uav", "unmanned aerial", "quadcopter", "fpv", "uas", "rpas", "drone lab", "anti drone",
                     "surveillance", "gimbal", "ground control station"],
        "contact_name": "Demo Contact (fictional)", "contact_email": "bd@aerovyom.example", "contact_phone": "+91-00000-00001",
    },
    {
        "name": "Kavachit Advanced Composites Ltd.",
        "sector": "Aerospace — Composites & Materials",
        "description": "Autoclave-cured carbon and glass fibre composite structures, radomes and ballistic protection panels for aerospace and defence.",
        "products_services": ["Carbon fibre structures", "Radomes", "Composite fairings", "Ballistic armour panels",
                              "Bulletproof jackets", "Kevlar helmets", "Composite UAV airframes", "Prepreg layup tooling"],
        "manufacturing_capabilities": ["Autoclave curing (3 m x 8 m)", "Resin transfer moulding", "5-axis CNC trimming of composites",
                                       "Ultrasonic NDT", "Clean room layup"],
        "certifications": ["AS9100D", "ISO 9001:2015", "NABL accredited test lab", "Udyam (Medium)"],
        "turnover_min_cr": 45.0, "turnover_max_cr": 70.0, "years_in_operation": 14,
        "previous_projects": ["Radome panels for a DRDO laboratory programme", "Composite fairings for a HAL helicopter line",
                              "Ballistic panels for armoured vehicle upgrade (Ministry of Defence)",
                              "Carbon fibre UAV airframes for two private drone OEMs"],
        "msme_status": "Medium", "startup_recognised": False, "make_in_india_local_content_pct": 72,
        "geographic_coverage": ["Maharashtra", "Karnataka", "Telangana", "Gujarat", "Delhi", "Uttar Pradesh"],
        "headquarters": "Pune, Maharashtra",
        "preferred_contract_min_lakh": 20, "preferred_contract_max_lakh": 2500,
        "technical_specializations": ["Carbon fibre", "Aramid / Kevlar", "Radome RF transparency", "Ballistic protection"],
        "keywords": ["composite", "carbon fibre", "carbon fiber", "radome", "kevlar", "aramid", "ballistic", "bulletproof",
                     "bullet proof", "armour", "helmet", "fairing", "prepreg", "fibre"],
        "contact_name": "Demo Contact (fictional)", "contact_email": "bd@kavachit.example", "contact_phone": "+91-00000-00002",
    },
    {
        "name": "Trishul Embedded Defence Electronics Pvt. Ltd.",
        "sector": "Defence — Electronics & Embedded Systems",
        "description": "Rugged embedded computers, RF modules, radar signal processing boards, test equipment and EW sub-systems built to MIL-STD.",
        "products_services": ["Radar signal processing boards", "RF transceiver modules", "Rugged embedded computers",
                              "Electronic warfare sub-systems", "Antenna systems", "Test and measurement jigs",
                              "Radar signal simulator", "Line replaceable units (LRU) repair", "Power supplies", "Night vision electronics"],
        "manufacturing_capabilities": ["SMT PCB assembly line", "Conformal coating", "Environmental stress screening chamber",
                                       "EMI/EMC pre-compliance lab", "FPGA design"],
        "certifications": ["ISO 9001:2015", "AS9100D", "JSS 55555 qualified processes", "Udyam (Small)"],
        "turnover_min_cr": 8.0, "turnover_max_cr": 15.0, "years_in_operation": 9,
        "previous_projects": ["Radar signal simulator for a Indian Air Force base repair depot",
                              "LRU repair and overhaul contract for Indian Navy", "RF modules for a Bharat Electronics programme",
                              "Rugged display computers for DRDO trials"],
        "msme_status": "Small", "startup_recognised": False, "make_in_india_local_content_pct": 55,
        "geographic_coverage": ["Pan-India"], "headquarters": "Hyderabad, Telangana",
        "preferred_contract_min_lakh": 3, "preferred_contract_max_lakh": 600,
        "technical_specializations": ["FPGA", "RF design", "Radar", "Electronic warfare", "MIL-STD-810/461", "Embedded software"],
        "keywords": ["radar", "electronic", "rf", "antenna", "transceiver", "fpga", "embedded", "pcb", "simulator",
                     "electronic warfare", "jammer", "lru", "oscilloscope", "spectrum analyzer", "power supply",
                     "night vision", "thermal imager", "communication", "radio"],
        "contact_name": "Demo Contact (fictional)", "contact_email": "bd@trishul-ede.example", "contact_phone": "+91-00000-00003",
    },
    {
        "name": "Sutradhar Precision Aero Components Pvt. Ltd.",
        "sector": "Aerospace — Precision Engineering & Components",
        "description": "Precision machined aerospace components, aircraft spares, ground support equipment and jigs/fixtures for MRO and OEM lines.",
        "products_services": ["Aircraft spares", "Helicopter spares", "Precision machined components", "Hydraulic fittings",
                              "Ground support equipment", "Jigs and fixtures", "Landing gear components", "Engine spares (build-to-print)"],
        "manufacturing_capabilities": ["5-axis CNC machining", "Titanium and Inconel machining", "CMM inspection",
                                       "Heat treatment (outsourced, NADCAP)", "Surface treatment and anodising"],
        "certifications": ["AS9100D", "ISO 9001:2015", "CEMILAC approved for build-to-print (select parts)", "Udyam (Medium)"],
        "turnover_min_cr": 60.0, "turnover_max_cr": 90.0, "years_in_operation": 22,
        "previous_projects": ["Build-to-print helicopter transmission components for Hindustan Aeronautics",
                              "Ground support equipment for an Indian Air Force base", "Aircraft spares for Indian Navy aviation",
                              "Machined satellite structure brackets for an ISRO centre"],
        "msme_status": "Medium", "startup_recognised": False, "make_in_india_local_content_pct": 80,
        "geographic_coverage": ["Karnataka", "Tamil Nadu", "Telangana", "Maharashtra", "Uttar Pradesh", "Odisha", "Kerala"],
        "headquarters": "Bengaluru, Karnataka",
        "preferred_contract_min_lakh": 10, "preferred_contract_max_lakh": 3000,
        "technical_specializations": ["5-axis machining", "Titanium", "Aerospace fasteners", "Build-to-print"],
        "keywords": ["aircraft", "helicopter", "spares", "machining", "machined", "cnc", "landing gear", "hydraulic",
                     "ground support", "jig", "fixture", "fitting", "aero", "engine", "satellite structure", "precision"],
        "contact_name": "Demo Contact (fictional)", "contact_email": "bd@sutradhar-aero.example", "contact_phone": "+91-00000-00004",
    },
]


def seed(db) -> None:
    if not db.scalar(select(Client).limit(1)):
        for c in DEMO_CLIENTS:
            db.add(Client(is_fictional=True, **c))
    if not db.get(Setting, "match_weights"):
        db.add(Setting(key="match_weights", value=dict(DEFAULT_WEIGHTS)))
    if not db.get(Setting, "schedule"):
        from . import config
        db.add(Setting(key="schedule", value={"digest_hour": config.DIGEST_HOUR, "digest_minute": config.DIGEST_MINUTE,
                                              "timezone": "Asia/Kolkata", "auto_run_agent": config.AUTO_RUN_AGENT_WITH_DIGEST}))
    if not db.get(Setting, "search_keywords"):
        from . import config
        db.add(Setting(key="search_keywords", value={"keywords": config.GEM_SEARCH_KEYWORDS,
                                                     "pages_per_keyword": config.GEM_PAGES_PER_KEYWORD}))
    for key, name, url, kind, notes in [
        ("gem", "Government e-Marketplace (GeM) BidPlus", "https://bidplus.gem.gov.in/all-bids", "live",
         "Primary source. Public bid listing read through a real browser session; bid PDFs from /showbidDocument."),
        ("manual", "Manual import (genuine GeM PDFs / CSV)", "", "manual",
         "Fallback for bids the user downloads themselves. Records are labelled as manually imported."),
    ]:
        if not db.scalar(select(Source).where(Source.key == key)):
            db.add(Source(key=key, name=name, base_url=url, kind=kind, notes=notes))
    db.commit()
