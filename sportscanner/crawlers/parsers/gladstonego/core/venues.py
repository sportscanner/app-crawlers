"""Gladstone Go tenant registry for the venue inventory.

Gladstone Go is the same booking engine as Mytime Active and Vision RCL, but
each operator is a separate tenant host. A venue needs the tenant host, the
site id and the court-hire activity id(s) for each sport it sells; all three
were verified live against the public availability API. Slugs match
``sportscanner/venues.json``.

``activity_ids`` is keyed by sport because one site can sell more than one
sport (Glasgow Club Scotstoun sells padel and badminton). Add a venue here
when it is added to venues.json; the crawler skips venues without an entry
rather than guessing a site or activity.
"""

from typing import Dict, List, TypedDict


class GladstoneTenant(TypedDict):
    host: str
    site_id: str
    activity_ids: Dict[str, List[str]]


# Tenants whose Cloudflare rules answer 403 to every GitHub runner and to the crawl
# server. Machines with "gladstonego-blocked" in CRAWL_SKIP_PROVIDERS do not contact
# them, so only a home connection crawls these. Remove a host once it lets us in.
CLOUD_BLOCKED_HOSTS = frozenset(
    {
        "activeblackpool.gladstonego.cloud",
        "activeleeds.gladstonego.cloud",
        "bewellwigan.gladstonego.cloud",
        "bhliveactive.gladstonego.cloud",
        "brunelsport.gladstonego.cloud",
        "cambridgesport.gladstonego.cloud",
        "chelmsfordcitysports.gladstonego.cloud",
        "demontfortuniversity.gladstonego.cloud",
        "edinburghleisure.gladstonego.cloud",
        "gedling.gladstonego.cloud",
        "glasgowclub.gladstonego.cloud",
        "kal.gladstonego.cloud",
        "leisuredundee.gladstonego.cloud",
        "nclsport.gladstonego.cloud",
        "nottinghamtenniscentre.gladstonego.cloud",
        "ocll.gladstonego.cloud",
        "queenssport.gladstonego.cloud",
        "soton.gladstonego.cloud",
        "sportaston.gladstonego.cloud",
        "traffordleisure.gladstonego.cloud",
        "uobsport.gladstonego.cloud",
        "vivacity.gladstonego.cloud",
        "westlothian.gladstonego.cloud",
        "wlv.gladstonego.cloud",
    }
)

GLADSTONE_TENANTS: Dict[str, GladstoneTenant] = {
    # Padel inventory (single-activity sites unless noted).
    "xcite-bathgate": {
        "host": "westlothian.gladstonego.cloud",
        "site_id": "BSC",
        "activity_ids": {"padel": ["BLCPTEN"]},
    },
    "the-triangle-leisure-centre-places-leisure": {
        "host": "placesleisure.gladstonego.cloud",
        "site_id": "149",
        "activity_ids": {"padel": ["149A001015"]},
    },
    "sports-centre-and-gym-university-of-cambridge": {
        "host": "cambridgesport.gladstonego.cloud",
        "site_id": "CBU",
        "activity_ids": {"padel": ["USCAPADWO02"]},
    },
    "glasgow-club-scotstoun": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRSLC",
        "activity_ids": {"padel": ["S0985"], "badminton": ["SA055"]},
    },
    "lexus-nottingham-tennis-centre": {
        "host": "nottinghamtenniscentre.gladstonego.cloud",
        "site_id": "NTC",
        "activity_ids": {"padel": ["NTCACT0301"]},
    },
    "stapleford-community-pavilion": {
        "host": "lleisure.gladstonego.cloud",
        "site_id": "STA",
        "activity_ids": {"padel": ["STAPAD005", "STAPAD006"]},
    },
    # Badminton: UK-wide expansion of tenants on already-supported Gladstone Go.
    "activeblackpool-bsc": {
        "host": "activeblackpool.gladstonego.cloud",
        "site_id": "BSC",
        "activity_ids": {"badminton": ["B3ACOMBAD1600", "BBADMINTON"]},
    },
    "activeblackpool-mpp": {
        "host": "activeblackpool.gladstonego.cloud",
        "site_id": "MPP",
        "activity_ids": {"badminton": ["MBADMINTON"]},
    },
    "activeblackpool-plc": {
        "host": "activeblackpool.gladstonego.cloud",
        "site_id": "PLC",
        "activity_ids": {"badminton": ["PBADMINTON"]},
    },
    "activeleeds-aire": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "AIRE",
        "activity_ids": {"badminton": ["AIACT00001"]},
    },
    "activeleeds-arml": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "ARML",
        "activity_ids": {"badminton": ["ARACT00001", "ARACT00002"]},
    },
    "activeleeds-fear": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "FEAR",
        "activity_ids": {"badminton": ["FEACT00001"]},
    },
    "activeleeds-garf": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "GARF",
        "activity_ids": {"badminton": ["GAACT00001"]},
    },
    "activeleeds-holt": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "HOLT",
        "activity_ids": {"badminton": ["HPACT00001"]},
    },
    "activeleeds-john": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "JOHN",
        "activity_ids": {"badminton": ["JSACT00001"]},
    },
    "activeleeds-kipp": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "KIPP",
        "activity_ids": {"badminton": ["KXACT00001"]},
    },
    "activeleeds-midd": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "MIDD",
        "activity_ids": {"badminton": ["MIACT00001"]},
    },
    "activeleeds-morl": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "MORL",
        "activity_ids": {"badminton": ["MOACT00002", "MOACT00001"]},
    },
    "activeleeds-puds": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "PUDS",
        "activity_ids": {"badminton": ["PUACT00001"]},
    },
    "activeleeds-roth": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "ROTH",
        "activity_ids": {"badminton": ["ROACT00001", "ROACT00002"]},
    },
    "activeleeds-scot": {
        "host": "activeleeds.gladstonego.cloud",
        "site_id": "SCOT",
        "activity_ids": {"badminton": ["SHACT00001"]},
    },
    "bewellwigan-alc": {
        "host": "bewellwigan.gladstonego.cloud",
        "site_id": "ALC",
        "activity_ids": {"badminton": ["ALCACT0201", "ALC4NSB19001126"]},
    },
    "bewellwigan-hlc": {
        "host": "bewellwigan.gladstonego.cloud",
        "site_id": "HLC",
        "activity_ids": {"badminton": ["HLCACT0201", "HLC4WB19001126"]},
    },
    "bewellwigan-llc": {
        "host": "bewellwigan.gladstonego.cloud",
        "site_id": "LLC",
        "activity_ids": {
            "badminton": ["LLCACT0201", "LLC1PNSB1400082", "LLC4CNS17001026"]
        },
    },
    "bewellwigan-rpl": {
        "host": "bewellwigan.gladstonego.cloud",
        "site_id": "RPL",
        "activity_ids": {
            "badminton": [
                "RPLACT0201",
                "RPL2CNS14000424",
                "RPL3NS17300424",
                "RPL4CNS17000424",
            ]
        },
    },
    "bhliveactive-bit": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "BIT",
        "activity_ids": {"badminton": ["BI4SACB11000326", "BIACT00001"]},
    },
    "bhliveactive-cha": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "CHA",
        "activity_ids": {"badminton": ["CHACT00001", "CH5SNSB18300126"]},
    },
    "bhliveactive-clc": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "CLC",
        "activity_ids": {"badminton": ["CLACT00001"]},
    },
    "bhliveactive-lit": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "LIT",
        "activity_ids": {"badminton": ["LIACT00001"]},
    },
    "bhliveactive-mou": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "MOU",
        "activity_ids": {"badminton": ["MOACT00001"]},
    },
    "bhliveactive-sde": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "SDE",
        "activity_ids": {"badminton": ["SDACT00001"]},
    },
    "bhliveactive-wim": {
        "host": "bhliveactive.gladstonego.cloud",
        "site_id": "WIM",
        "activity_ids": {"badminton": ["WIACT00001", "WI3SNSB10150626"]},
    },
    "brunelsport-ub": {
        "host": "brunelsport.gladstonego.cloud",
        "site_id": "UB",
        "activity_ids": {"badminton": ["NHBADMINTON", "SHBAD"]},
    },
    "chelmsfordcitysports-csac": {
        "host": "chelmsfordcitysports.gladstonego.cloud",
        "site_id": "CSAC",
        "activity_ids": {"badminton": ["CBADMINTON"]},
    },
    "chelmsfordcitysports-dsc": {
        "host": "chelmsfordcitysports.gladstonego.cloud",
        "site_id": "DSC",
        "activity_ids": {"badminton": ["DBADMINTON60", "D6CLNSB09000226"]},
    },
    "demontfortuniversity-qe2": {
        "host": "demontfortuniversity.gladstonego.cloud",
        "site_id": "QE2",
        "activity_ids": {
            "badminton": [
                "DMUACT710300926",
                "DMUACT711300926",
                "DMUACT511000926",
                "DMUACT216000926",
                "BADMINTON00146",
                "DMUACT216310926",
                "DMUACT221000926",
                "DMUSPT217321026",
                "DMUSPT120321026",
                "DMUSPT420311026",
                "DMUSPT420321026",
                "DMUSPT120331026",
                "DMUSPT119020926",
                "DMUSPT217311026",
                "DMUSPT420331026",
                "DMUACT516000926",
            ]
        },
    },
    "edinburghleisure-aplc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "APLC",
        "activity_ids": {
            "badminton": ["APLC00000002205", "APLC00000002200"],
            "pickleball": ["APLC00000002650", "APLC00000002651"],
        },
    },
    "edinburghleisure-cltc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "CLTC",
        "activity_ids": {
            "badminton": ["CLTC00000002205", "CLTC00000002200"],
            "pickleball": ["CLTC00000002650", "CLTC00000002651"],
        },
    },
    "edinburghleisure-cuchs": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "CUCHS",
        "activity_ids": {"badminton": ["CUCHS0000002200"]},
    },
    "edinburghleisure-dlc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "DLC",
        "activity_ids": {
            "badminton": ["DLC000000002209", "DLC000000002200"],
            "pickleball": ["DLC000000002650", "DLC000000002651"],
        },
    },
    "edinburghleisure-glc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "GLC",
        "activity_ids": {
            "badminton": ["GLC000000002205", "GLC000000002200"],
            "pickleball": ["GLC000000002650", "GLC000000002651"],
        },
    },
    "edinburghleisure-jksc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "JKSC",
        "activity_ids": {
            "badminton": ["JKSC00000002202", "JKSC00000002200"],
            "pickleball": ["JKSC00000002654", "JKSC00000002655"],
        },
    },
    "edinburghleisure-klc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "KLC",
        "activity_ids": {
            "badminton": ["KLC000000002202", "KLC000000002200"],
            "pickleball": ["KLC000000002650", "KLC000000002651"],
        },
    },
    "edinburghleisure-msc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "MSC",
        "activity_ids": {
            "badminton": ["MSC000000002204", "MSC000000002205"],
            "pickleball": ["MSC000000002650", "MSC000000002652"],
        },
    },
    "edinburghleisure-qhrc": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "QHRC",
        "activity_ids": {"badminton": ["QHRC00000002200", "QHRC00000002203"]},
    },
    "edinburghleisure-ta": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "TA",
        "activity_ids": {"badminton": ["TA0000000002200"]},
    },
    "edinburghleisure-whec": {
        "host": "edinburghleisure.gladstonego.cloud",
        "site_id": "WHEC",
        "activity_ids": {
            "badminton": ["WHHS00000002200"],
            "pickleball": ["WHHS00000002650"],
        },
    },
    "gedling-cflc": {
        "host": "gedling.gladstonego.cloud",
        "site_id": "CFLC",
        "activity_ids": {"badminton": ["ACTCF00021"]},
    },
    "gedling-rlc": {
        "host": "gedling.gladstonego.cloud",
        "site_id": "RLC",
        "activity_ids": {"badminton": ["ACTRL00001"]},
    },
    "glasgowclub-srbel": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRBEL",
        "activity_ids": {"badminton": ["S0100"]},
    },
    "glasgowclub-srcav": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRCAV",
        "activity_ids": {"badminton": ["S8008", "S8191"]},
    },
    "glasgowclub-srcsc": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRCSC",
        "activity_ids": {"badminton": ["S3812"]},
    },
    "glasgowclub-srddc": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRDDC",
        "activity_ids": {"badminton": ["S1003"]},
    },
    "glasgowclub-srglc": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRGLC",
        "activity_ids": {"badminton": ["CUTGORL11002644", "CUTGORL11003002", "S0800"]},
    },
    "glasgowclub-srkhi": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRKHI",
        "activity_ids": {"badminton": ["S1501"]},
    },
    "glasgowclub-srmlc": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRMLC",
        "activity_ids": {"badminton": ["S6700"]},
    },
    "glasgowclub-srspr": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRSPR",
        "activity_ids": {"badminton": ["S1101"]},
    },
    "glasgowclub-srtlc": {
        "host": "glasgowclub.gladstonego.cloud",
        "site_id": "SRTLC",
        "activity_ids": {"badminton": ["S0501"]},
    },
    "inverclyde-gsc": {
        "host": "inverclyde.gladstonego.cloud",
        "site_id": "GSC",
        "activity_ids": {"badminton": ["GSCSHL00100", "GSCSHL0001"], "pickleball": ["GSCSHL0008", "GSCSHL0009"]},
    },
    "inverclyde-los": {
        "host": "inverclyde.gladstonego.cloud",
        "site_id": "LOS",
        "activity_ids": {"badminton": ["LOSSHL0001"], "pickleball": ["LOSSHL0008"]},
    },
    "kal-bstc": {
        "host": "kal.gladstonego.cloud",
        "site_id": "BSTC",
        "activity_ids": {
            "badminton": [
                "BSTSHALBAD90W01",
                "BSTSHALBAD60W01",
                "BSTGYMBAD60W01",
                "BSTGYMBAD90W01",
            ]
        },
    },
    "kal-cvlc": {
        "host": "kal.gladstonego.cloud",
        "site_id": "CVLC",
        "activity_ids": {"badminton": ["CVLSHABAD60W03"]},
    },
    "kal-hlc": {
        "host": "kal.gladstonego.cloud",
        "site_id": "HLC",
        "activity_ids": {
            "badminton": ["HLC8SSHBAD60W1", "HLCMSHA1BAD60W1", "HLCMSHA1BAD60W2"]
        },
    },
    "leisuredundee-03": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "03",
        "activity_ids": {"badminton": ["03BADBOOK"]},
    },
    "leisuredundee-04": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "04",
        "activity_ids": {"badminton": ["04BADBOOK"]},
    },
    "leisuredundee-06": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "06",
        "activity_ids": {"badminton": ["06BADBOOK", "06BADBOOK02"]},
    },
    "leisuredundee-07": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "07",
        "activity_ids": {"badminton": ["07BADBOOK", "07BADBOOK02"]},
    },
    "leisuredundee-16": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "16",
        "activity_ids": {"badminton": ["16BADBOOK", "16BADBOOK02"]},
    },
    "leisuredundee-20": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "20",
        "activity_ids": {"badminton": ["20BADBOOK", "20BADBOOK01"]},
    },
    "leisuredundee-21": {
        "host": "leisuredundee.gladstonego.cloud",
        "site_id": "21",
        "activity_ids": {"badminton": ["21BADBOOK"]},
    },
    "leisurefocus-blc": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "BLC",
        "activity_ids": {"badminton": ["BBADMINTON", "BBBADMINTON", "BFAMBADBAYLIS", "BFAMBADMINTON"], "pickleball": ["BPICKLEBALL"], "squash": ["BSQUASH"], "tennis": ["BTENNISOUTDOOR"]},
    },
    "leisurefocus-cglc": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "CGLC",
        "activity_ids": {"badminton": ["GBADMINTON", "GFAMBADMINTON"], "tennis": ["GTENNIS"]},
    },
    "leisurefocus-clc": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "CLC",
        "activity_ids": {"badminton": ["CBADMINTON", "CSHBADMINTON", "CBADMINTONGYM", "CFAMBADMINTON", "CSHWKBADMINTON", "CWKBADMINTON", "CWKGYMBADMINTON"], "pickleball": ["CPICKLEBALLGYM", "CPICKLEBALLSPH", "CWKGYMPICKLEBAL", "CWKPICKLEBALL"], "squash": ["CSQUASH"], "tennis": ["CTENNIS"]},
    },
    "leisurefocus-dms": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "DMS",
        "activity_ids": {"badminton": ["DBADMINTON"]},
    },
    "leisurefocus-fplc": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "FPLC",
        "activity_ids": {"badminton": ["FBADMINTON", "FFAMBADMINTON"], "tennis": ["FTENNIS"]},
    },
    "leisurefocus-wlc": {
        "host": "leisurefocus.gladstonego.cloud",
        "site_id": "WLC",
        "activity_ids": {"badminton": ["WBADMINTON", "WBADMINTON1", "WFAMBADMINTON"]},
    },
    "nclsport-nusc": {
        "host": "nclsport.gladstonego.cloud",
        "site_id": "NUSC",
        "activity_ids": {
            "badminton": [
                "K153NUUTXFLEDRU",
                "8E00570E2KJ1B2F",
                "ACT0000001",
                "ACT0000002",
                "K6H4D3GVV4Z1C6D",
            ]
        },
    },
    "ocll-1": {
        "host": "ocll.gladstonego.cloud",
        "site_id": "1",
        "activity_ids": {"badminton": ["OSCBAD"]},
    },
    "ocll-14": {
        "host": "ocll.gladstonego.cloud",
        "site_id": "14",
        "activity_ids": {"badminton": ["RADBADMINT"]},
    },
    "ocll-4": {
        "host": "ocll.gladstonego.cloud",
        "site_id": "4",
        "activity_ids": {"badminton": ["FAILSBAD"]},
    },
    "oriam-oriam": {
        "host": "oriam.gladstonego.cloud",
        "site_id": "ORIAM",
        "activity_ids": {"badminton": ["ORI2SH214000926", "ORI2SH11200061", "ORI2SH112000610", "ORI2SH214000127", "SPHBAD02"], "pickleball": ["SPHPBALL01"], "squash": ["SQUASH01"]},
    },
    "queenssport-ho": {
        "host": "queenssport.gladstonego.cloud",
        "site_id": "HO",
        "activity_ids": {
            "badminton": [
                "BMHC1",
                "BADWEB1",
                "ARCHERYQUB5",
                "QUBBADMINTON26",
                "QUBBADMINTON437",
                "CHINESEBADMINTO",
            ]
        },
    },
    "soton-sw": {
        "host": "soton.gladstonego.cloud",
        "site_id": "SW",
        "activity_ids": {
            "badminton": [
                "H7BADMI14001026",
                "H2BADMI10000926",
                "H4BADMI19301026",
                "H1BADMI17000926",
                "H7BADMI14011026",
                "H1BADMI17001026",
                "H4BADMI19311026",
                "H2BADMI10001026",
                "H5BADMI19001026",
                "H1BADMI19000926",
                "H5BADMI19011026",
                "H1BADMI19001026",
                "HIFCASBADM1",
                "H5BADMI19031026",
                "H5BADMI19051026",
                "H4BADMI18011026",
                "H4BADMI18000127",
                "H6BADMI15001026",
                "H7BADMI17001026",
                "H6BADMI15011026",
                "H7BADMI17011026",
                "H5BADMI19021026",
                "H5BADMI19041026",
            ]
        },
    },
    "sportaston-wsc": {
        "host": "sportaston.gladstonego.cloud",
        "site_id": "WSC",
        "activity_ids": {"badminton": ["WSCACT0001", "WSCACT0004"]},
    },
    "traffordleisure-bar": {
        "host": "traffordleisure.gladstonego.cloud",
        "site_id": "BAR",
        "activity_ids": {"badminton": ["BBADMINTON4", "BSBADMINTON2", "BBADMINTON1"]},
    },
    "traffordleisure-sal": {
        "host": "traffordleisure.gladstonego.cloud",
        "site_id": "SAL",
        "activity_ids": {
            "badminton": ["EBADMINTON1", "E2CL1300STA0223", "E4CLSTB13300826"]
        },
    },
    "traffordleisure-str": {
        "host": "traffordleisure.gladstonego.cloud",
        "site_id": "STR",
        "activity_ids": {"badminton": ["SBADMINTON11", "SBADMINTON1"]},
    },
    "traffordleisure-urm": {
        "host": "traffordleisure.gladstonego.cloud",
        "site_id": "URM",
        "activity_ids": {"badminton": ["EUADMINTON1"]},
    },
    "uobsport-gill": {
        "host": "uobsport.gladstonego.cloud",
        "site_id": "GILL",
        "activity_ids": {
            "badminton": [
                "TDNJ79TYDVRRQUI",
                "TDT12618",
                "TDT12619",
                "TDT12620",
                "TDT12621",
                "TDT12623",
                "NBSHCT1",
                "NBSHCT5",
                "SM7N0A7SNXBIZ77",
                "ES5ZLPALUF0GYSM",
                "NBSHCT13",
                "NBSHCT14",
            ]
        },
    },
    "uofgsport-uog": {
        "host": "uofgsport.gladstonego.cloud",
        "site_id": "UOG",
        "activity_ids": {
            "badminton": [
                "ACTST00001",
                "ACTST00002",
                "BADMINTONDROPS1",
                "BADMINTONDROPS2",
            ],
            "squash": ["ACTGS0091"],
            "tennis": ["ACTGS0301"],
        },
    },
    "uwe-ho": {
        "host": "uwe.gladstonego.cloud",
        "site_id": "HO",
        "activity_ids": {
            "badminton": [
                "SS4BAD04926",
                "SS4BAD3926",
                "SS3BADM251126",
                "SS1BAD14926",
                "SS1BAD4127",
                "SS2BAD231225",
                "SS7BAD27627",
                "SS5BAD4926",
                "SS7BAD25102026",
                "WEBAC032",
                "WEBAC033",
            ],
            "tennis": ["AC150", "AC153"],
        },
    },
    "vivacity-blc": {
        "host": "vivacity.gladstonego.cloud",
        "site_id": "BLC",
        "activity_ids": {"badminton": ["BLCACT0201", "BLCACT0202", "BLCACT0217"]},
    },
    "vivacity-hlc": {
        "host": "vivacity.gladstonego.cloud",
        "site_id": "HLC",
        "activity_ids": {"badminton": ["HLCACT0201"]},
    },
    "vivacity-wlc": {
        "host": "vivacity.gladstonego.cloud",
        "site_id": "WLC",
        "activity_ids": {"badminton": ["WLCACT0201"]},
    },
    "wlv-wals": {
        "host": "wlv.gladstonego.cloud",
        "site_id": "WALS",
        "activity_ids": {"badminton": ["WBADMINTON"]},
    },
    "activehartlepool-bsc": {
        "host": "activehartlepool.gladstonego.cloud",
        "site_id": "BSC",
        "activity_ids": {"badminton": ["BSACT00001"]},
    },
    "activehartlepool-hsc": {
        "host": "activehartlepool.gladstonego.cloud",
        "site_id": "HSC",
        "activity_ids": {"badminton": ["HSACT00001"]},
    },
    "activeleicester-alc": {
        "host": "activeleicester.gladstonego.cloud",
        "site_id": "ALC",
        "activity_ids": {"badminton": ["ALCOUBAD01"]},
    },
    "activeleicester-blc": {
        "host": "activeleicester.gladstonego.cloud",
        "site_id": "BLC",
        "activity_ids": {"badminton": ["BLCOUBAD01"], "pickleball": ["BLCOUPIC01"]},
    },
    "activeleicester-elc": {
        "host": "activeleicester.gladstonego.cloud",
        "site_id": "ELC",
        "activity_ids": {"badminton": ["ELCOUBAD01"]},
    },
    "activeleicester-lllc": {
        "host": "activeleicester.gladstonego.cloud",
        "site_id": "LLLC",
        "activity_ids": {"badminton": ["LLCOUBAD01"], "squash": ["LLCOUSQU01"]},
    },
    "activeleicester-nplc": {
        "host": "activeleicester.gladstonego.cloud",
        "site_id": "NPLC",
        "activity_ids": {"squash": ["NPCOUSQU01"]},
    },
    "bcpcouncil-ash": {
        "host": "bcpcouncil.gladstonego.cloud",
        "site_id": "ASH",
        "activity_ids": {"badminton": ["AACT005012"], "pickleball": ["AACT005018"], "tennis": ["AACT005025"]},
    },
    "bcpcouncil-bowl": {
        "host": "bcpcouncil.gladstonego.cloud",
        "site_id": "BOWL",
        "activity_ids": {"badminton": ["BFUN00000000012"], "pickleball": ["BFUN00000000021"]},
    },
    "bcpcouncil-ros": {
        "host": "bcpcouncil.gladstonego.cloud",
        "site_id": "ROS",
        "activity_ids": {"badminton": ["RACT005012", "RACT005016"], "pickleball": ["RACT005040", "RACT005041"], "tennis": ["RACT005025", "RACT005026", "RACT005027", "RACT005028"]},
    },
    "bcpcouncil-trm": {
        "host": "bcpcouncil.gladstonego.cloud",
        "site_id": "TRM",
        "activity_ids": {"badminton": ["TACT000010", "TACT000001"], "pickleball": ["TACT000004", "TACT000006"], "squash": ["TACT000031"]},
    },
    "balanceandarena-are": {
        "host": "balanceandarena.gladstonego.cloud",
        "site_id": "ARE",
        "activity_ids": {"badminton": ["ARENAACT0012"], "pickleball": ["ARENAPICKLENEW"], "squash": ["ARENAACT0201", "ARENAACT0202"]},
    },
    "beactiveurmston-bau": {
        "host": "beactiveurmston.gladstonego.cloud",
        "site_id": "BAU",
        "activity_ids": {"badminton": ["BSHALL00001"], "pickleball": ["BSHALL00006"]},
    },
    "bssc-bssc": {
        "host": "bssc.gladstonego.cloud",
        "site_id": "BSSC",
        "activity_ids": {"badminton": ["BADMINTON"], "squash": ["SQUASH"]},
    },
    "brookessport-head": {
        "host": "brookessport.gladstonego.cloud",
        "site_id": "HEAD",
        "activity_ids": {"badminton": ["HEACT00009"], "squash": ["HEACT00701"]},
    },
    "burycouncil-clc": {
        "host": "burycouncil.gladstonego.cloud",
        "site_id": "CLC",
        "activity_ids": {"badminton": ["CLCABD001"], "squash": ["CLCACT0020"]},
    },
    "cardiffmet-ho": {
        "host": "cardiffmet.gladstonego.cloud",
        "site_id": "HO",
        "activity_ids": {"squash": ["SQPAP"]},
    },
    "carnbrealc-cblc": {
        "host": "carnbrealc.gladstonego.cloud",
        "site_id": "CBLC",
        "activity_ids": {"badminton": ["ACT0000202"], "pickleball": ["ACT0000251"], "squash": ["ACT0000301"]},
    },
    "castlepoint-wfsc": {
        "host": "castlepoint.gladstonego.cloud",
        "site_id": "WFSC",
        "activity_ids": {"badminton": ["WMGENIRE6"], "pickleball": ["WMGENIRE7"]},
    },
    "catterickleisurecentre-clc": {
        "host": "catterickleisurecentre.gladstonego.cloud",
        "site_id": "CLC",
        "activity_ids": {"badminton": ["CACT000001"], "pickleball": ["CACT000003"]},
    },
    "coventryuni-cusc": {
        "host": "coventryuni.gladstonego.cloud",
        "site_id": "CUSC",
        "activity_ids": {"badminton": ["BADMINTONMINOR"]},
    },
    "hlh-alsp": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "ALSP",
        "activity_ids": {"badminton": ["AL0AH01A0450921", "AL0AH01A0451020"]},
    },
    "hlh-avlc": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "AVLC",
        "activity_ids": {"badminton": ["AV0AH01A0600924"]},
    },
    "hlh-bilc": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "BILC",
        "activity_ids": {"badminton": ["BI0GH01A0600720"], "pickleball": ["BI0AH01A0600325"]},
    },
    "hlh-cacc": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "CACC",
        "activity_ids": {"badminton": ["CA0GH01A0600921"], "pickleball": ["CA0GH05A0600925", "CA0GH05A0600824"]},
    },
    "hlh-dwlc": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "DWLC",
        "activity_ids": {"badminton": ["DW0AH01A0450422"]},
    },
    "hlh-wksp": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "WKSP",
        "activity_ids": {"badminton": ["WK0GH01A0600524"]},
    },
    "hlh-invl": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "INVL",
        "activity_ids": {"badminton": ["IL0GH01A0450821"], "pickleball": ["IL0GH01A0451124"]},
    },
    "hlh-lgps": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "LGPS",
        "activity_ids": {"badminton": ["LGBAD1"]},
    },
    "hlh-lalc": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "LALC",
        "activity_ids": {"squash": ["LA0SC05A4004202"]},
    },
    "hlh-iosp": {
        "host": "hlh.gladstonego.cloud",
        "site_id": "IOSP",
        "activity_ids": {"badminton": ["IO0GH01A0600621"]},
    },
    "inverclyde-bac": {
        "host": "inverclyde.gladstonego.cloud",
        "site_id": "BAC",
        "activity_ids": {"squash": ["BACSQU0001"]},
    },
    "jubileehalltrust-cc": {
        "host": "jubileehalltrust.gladstonego.cloud",
        "site_id": "CC",
        "activity_ids": {"badminton": ["CBADMINTON"], "tennis": ["CTENNIS"]},
    },
    "lleisure-cho": {
        "host": "lleisure.gladstonego.cloud",
        "site_id": "CHO",
        "activity_ids": {"badminton": ["CHOSPH0001", "CHOSPH0100"], "pickleball": ["CHOSPH0010"], "squash": ["CHOACT0021"]},
    },
    "magnavitae-merd": {
        "host": "magnavitae.gladstonego.cloud",
        "site_id": "MERD",
        "activity_ids": {"badminton": ["MLC SH B1", "MLC SH B12"], "pickleball": ["MLC SH P1", "MLC SH P12"]},
    },
    "marjonsport-ucpms": {
        "host": "marjonsport.gladstonego.cloud",
        "site_id": "UCPMS",
        "activity_ids": {"badminton": ["MACT000001"], "pickleball": ["MACT000002", "MACT000003"]},
    },
    "oneleisure-hunt": {
        "host": "oneleisure.gladstonego.cloud",
        "site_id": "HUNT",
        "activity_ids": {"badminton": ["H1001"], "pickleball": ["H1006"], "squash": ["H9001"]},
    },
    "oneleisure-rams": {
        "host": "oneleisure.gladstonego.cloud",
        "site_id": "RAMS",
        "activity_ids": {"badminton": ["R1001"], "pickleball": ["R1001B"]},
    },
    "oneleisure-sawt": {
        "host": "oneleisure.gladstonego.cloud",
        "site_id": "SAWT",
        "activity_ids": {"badminton": ["S100B"], "pickleball": ["S1006B"]},
    },
    "oneleisure-sivi": {
        "host": "oneleisure.gladstonego.cloud",
        "site_id": "SIVI",
        "activity_ids": {"badminton": ["I1001"], "pickleball": ["I1001B"]},
    },
    "oneleisure-neot": {
        "host": "oneleisure.gladstonego.cloud",
        "site_id": "NEOT",
        "activity_ids": {"badminton": ["N1001B"], "pickleball": ["N1002B"], "squash": ["N9001"]},
    },
    "franklee-flc": {
        "host": "franklee.gladstonego.cloud",
        "site_id": "FLC",
        "activity_ids": {"badminton": ["ACT0000041"], "squash": ["ACT0000061"], "tennis": ["ACT0000021"]},
    },
    "sportwarwick-ho": {
        "host": "sportwarwick.gladstonego.cloud",
        "site_id": "HO",
        "activity_ids": {"badminton": ["BADMINTONA", "WWBADMINTON"], "pickleball": ["PICKLEBALL"], "squash": ["SQUASH"]},
    },
    # Venue 360 keeps years of retired activities in its catalogue. These are the four
    # that its site lets the public book. Tennis is indoor first, so an indoor court
    # is the one shown when both are free at the same time.
    "venue360-ho": {
        "host": "venue360.gladstonego.cloud",
        "site_id": "HO",
        "activity_ids": {
            "badminton": ["SHALLBAD002"],
            "pickleball": ["SHALLPICKLEBALL"],
            "squash": ["SQUASH0002"],
            "tennis": ["ITENNIS60", "OTENNIS60"],
        },
    },
    # Found in December 2026 by following booking links from venue websites.
    "wellingtonclub-wce": {
        "host": "wellingtonclub.gladstonego.cloud",
        "site_id": "WCE",
        "activity_ids": {
            "badminton": ["BADMINTON"],
            "pickleball": ["PICKLEBALL"],
            "squash": ["SQUASH"],
            "tennis": ["TENNISASTRO"],
        },
    },
    "stdunstans-lc": {
        "host": "stdunstans.gladstonego.cloud",
        "site_id": "LC",
        "activity_ids": {
            "badminton": ["SACT00001"],
        },
    },
    "uniquefitness-uf": {
        "host": "uniquefitness.gladstonego.cloud",
        "site_id": "UF",
        "activity_ids": {
            "badminton": ["BADMINTON"],
            "squash": ["SQUASH"],
            "tennis": ["TENNIS"],
        },
    },
    "jagssportsclub-jags": {
        "host": "jagssportsclub.gladstonego.cloud",
        "site_id": "JAGS",
        "activity_ids": {
            "badminton": ["BADMINTON-"],
            "pickleball": ["PICKLEBALL-"],
            "squash": ["SQUASH"],
            "tennis": ["TENNIS  COURT"],
        },
    },
    "southnorfolkleisure-fesc": {
        "host": "southnorfolkleisure.gladstonego.cloud",
        "site_id": "FESC",
        "activity_ids": {
            "badminton": ["FEACT00001"],
            "pickleball": ["FEACT00003"],
            "tennis": ["FESACT0064", "FESACT0065", "FESACT0066"],
        },
    },
    "southnorfolkleisure-kp": {
        "host": "southnorfolkleisure.gladstonego.cloud",
        "site_id": "KP",
        "activity_ids": {
            "badminton": ["KPACT00101"],
            "pickleball": ["KPACT00102"],
        },
    },
    "southnorfolkleisure-lslc": {
        "host": "southnorfolkleisure.gladstonego.cloud",
        "site_id": "LSLC",
        "activity_ids": {
            "badminton": ["LSLACT0001"],
            "pickleball": ["LSLACT0021"],
        },
    },
    "southnorfolkleisure-wlc": {
        "host": "southnorfolkleisure.gladstonego.cloud",
        "site_id": "WLC",
        "activity_ids": {
            "badminton": ["WLCACT0001"],
            "pickleball": ["WLCACT0021"],
        },
    },
    "cricklade-clc": {
        "host": "cricklade.gladstonego.cloud",
        "site_id": "CLC",
        "activity_ids": {
            "badminton": ["CACT001001"],
            "pickleball": ["CACT001036"],
        },
    },
}
