"""Bookteq venues: the operator's subdomain and the id of the place in its feed.

Only places where a member of the public could book a single court when they were
added (December 2026). Many more are listed in the feeds but rent out whole halls
or have no open slots. Slugs match ``sportscanner/venues.json``.
"""

from typing import Dict, TypedDict


class BookteqVenue(TypedDict):
    operator: str
    place_id: str


BOOKTEQ_VENUES: Dict[str, BookteqVenue] = {
    "alder-community-high-school": {
        "operator": "actihire",
        "place_id": "1519d950-f4a6-4c8c-a09d-d5fefd33003e",
    },
    "all-saints-catholic-college": {
        "operator": "actihire",
        "place_id": "79fee73c-5c1a-4cfb-9df5-26797c0d0110",
    },
    "boston-spa-academy": {
        "operator": "actihire",
        "place_id": "b33cd7cb-d587-4359-912f-fc725e070cfd",
    },
    "ellesmere-port-catholic-high-school": {
        "operator": "actihire",
        "place_id": "1dd3648c-e4f5-43e1-961f-f5b8ae7c83aa",
    },
    "holy-trinity-academy": {
        "operator": "actihire",
        "place_id": "80ec4a0f-656c-4bd4-95ba-e86457aa8ca2",
    },
    "john-taylor-free-school": {
        "operator": "actihire",
        "place_id": "a8a773bf-aa29-4db7-b451-50da1b72134d",
    },
    "lady-manners-school": {
        "operator": "actihire",
        "place_id": "d9034311-3292-4d24-80c8-720a136bd730",
    },
    "lostock-high-school": {
        "operator": "actihire",
        "place_id": "b50f3302-1fd3-4cfb-b2ee-d8a140244b6c",
    },
    "newsome-academy": {
        "operator": "actihire",
        "place_id": "c7250f01-e576-463a-a1df-19558de25a3d",
    },
    "outwood-academy-newbold": {
        "operator": "actihire",
        "place_id": "64d0d793-e1f8-4d6b-8fd9-e157c3d252ad",
    },
    "park-lane-academy": {
        "operator": "actihire",
        "place_id": "6a699400-3d11-4c90-8a00-8660e00291b1",
    },
    "rossington-all-saints-academy": {
        "operator": "actihire",
        "place_id": "451d6928-46e8-40b9-a1dc-0c2c67c750be",
    },
    "rugeley-john-taylor-school": {
        "operator": "actihire",
        "place_id": "99837e08-77cd-4d31-ae39-6ca7ed346703",
    },
    "ryburn-valley-high-school": {
        "operator": "actihire",
        "place_id": "f5e7bb8a-9c82-4daf-bde7-7ffea501ab69",
    },
    "salford-city-academy": {
        "operator": "actihire",
        "place_id": "8b2be1eb-4f3b-4821-8a38-4df4378a4eb2",
    },
    "st-thomas-more-rc-college": {
        "operator": "actihire",
        "place_id": "c156d6bd-33cb-4040-8d31-7998c4c9945d",
    },
    "the-halifax-academy": {
        "operator": "actihire",
        "place_id": "0436b976-a893-4b24-95c4-d40a8be49156",
    },
    "vision-west-nottinghamshire-college": {
        "operator": "actihire",
        "place_id": "056aa3f1-da37-4c90-b630-313e38f27cd8",
    },
    "ashmole-academy": {
        "operator": "ashmoletrust",
        "place_id": "3a5ae058-b425-4ec1-bb43-6842f8cdee2c",
    },
    "bishop-challoner-sports-centre": {
        "operator": "bishopchallonersportscentre",
        "place_id": "43f86d02-be0c-4249-ba4a-637f57cfbea0",
    },
    "blue-flames-sporting-club": {
        "operator": "blueflamessportingclublimited",
        "place_id": "1a8af388-c694-4dc8-8864-178a19167bc5",
    },
    "bolder-academy": {
        "operator": "bolderacademy",
        "place_id": "0127c9ee-552b-45f6-8100-2c7f48b23942",
    },
    "chauncy-school": {
        "operator": "chauncyschool",
        "place_id": "bbeca830-e609-484c-a070-3fe5a0ff06f7",
    },
    "danbury-leisure-centre": {
        "operator": "danburyparishcouncil",
        "place_id": "68c259ff-b496-4f60-9630-abd3264c0358",
    },
    "enfield-drill-hall-sports-club": {
        "operator": "enfielddrillhallsportsclub",
        "place_id": "b60a538e-4b6b-4672-873f-acc9ca90f2b8",
    },
    "featherstone-sports-centre": {
        "operator": "featherstonesportscentre",
        "place_id": "4ba8eeff-fb64-486d-a908-9f89f10060fe",
    },
    "gravesham-legend-sports": {
        "operator": "graveshamlegendsports",
        "place_id": "173d777b-01f6-44cb-951b-6fa424353580",
    },
    "buxton-sports-centre": {
        "operator": "harpurhillsportscentrecic",
        "place_id": "67d00633-0786-43df-8d90-560bb3214f4f",
    },
    "kingsway-park-high-school": {
        "operator": "kingswayparkhighschool",
        "place_id": "0332a318-44d7-4d08-9f8d-ecf326ddd602",
    },
    "lifestyle-fitness-langport": {
        "operator": "lifestylefitness",
        "place_id": "789ca5a7-90c7-4acc-9a41-06f032de5a85",
    },
    "lightwater-leisure-centre": {
        "operator": "lifestylefitness",
        "place_id": "3d0dfade-2a2f-45ed-a4fd-37e74f212f31",
    },
    "coombe-wood-school": {
        "operator": "lrso",
        "place_id": "3955f677-61da-4293-bf45-cf82a2528d01",
    },
    "manchester-communication-academy": {
        "operator": "manchestercommunicationacademy",
        "place_id": "057bd231-c37e-49d6-a6db-c3862731fd1f",
    },
    "priory-pembroke-academy": {
        "operator": "prioryfederation",
        "place_id": "140d7e45-4c1f-4179-a78a-69147cccfff9",
    },
    "aldenham-school-sports-centre": {
        "operator": "schoolenterprises",
        "place_id": "1c97fe52-2797-4ca3-b86b-111ea8846773",
    },
    "beaumont-school": {
        "operator": "schoolenterprises",
        "place_id": "de591bb5-90ec-4854-b7c3-71b8bc44e2d7",
    },
    "copthall-school": {
        "operator": "schoolenterprises",
        "place_id": "b3ace6b9-7f7a-42c3-8bfc-52cdbafc85dd",
    },
    "loreto-college": {
        "operator": "schoolenterprises",
        "place_id": "ad5c9e92-d0fc-41a1-8638-e70300a21dd2",
    },
    "wren-academy-enfield": {
        "operator": "schoolenterprises",
        "place_id": "51ffa510-af05-4086-a594-623341e0d26a",
    },
    "courts-club": {
        "operator": "shikogroupltd",
        "place_id": "80bd32a7-31b7-4935-9028-7cd13dd1d893",
    },
    "singh-sabha-sports-centre": {
        "operator": "singhsabhasportscentre",
        "place_id": "cd8f4f27-6fb7-4a56-93a3-ed9a1e1b2df3",
    },
    "stanley-primary-school": {
        "operator": "stanleyprimaryschool",
        "place_id": "73f7da0a-9833-4736-8975-944649e3a139",
    },
    "st-georges-school-harpenden": {
        "operator": "stgeorgesschool",
        "place_id": "0efd8c20-42f0-49f8-bc2f-67f6efdd2b30",
    },
    "stowe-school": {
        "operator": "stoweenterprisesltd",
        "place_id": "1296ca43-712e-4ccc-a886-639a25036789",
    },
    "the-angmering-school": {
        "operator": "theangmeringschool",
        "place_id": "fe74c0dc-0a6d-4229-9435-c98eff4d1fbe",
    },
    "wells-cathedral-school": {
        "operator": "wellscathedral",
        "place_id": "5bd5bec7-100a-4f95-874b-7f36930aa0e9",
    },
    "west-heath-primary-school": {
        "operator": "westheathprimaryschool",
        "place_id": "4530722a-67f8-4233-8094-1cebe7fa842f",
    },
}
