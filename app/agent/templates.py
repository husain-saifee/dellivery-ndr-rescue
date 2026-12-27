from __future__ import annotations

from typing import Any

SLOT_LABELS: dict[str, dict[str, str]] = {
    "en": {"morning": "morning (9 AM - 1 PM)", "afternoon": "afternoon (1 PM - 5 PM)", "evening": "evening (5 PM - 9 PM)"},
    "hinglish": {"morning": "subah (9 AM - 1 PM)", "afternoon": "dopahar (1 PM - 5 PM)", "evening": "shaam (5 PM - 9 PM)"},
    "hi": {"morning": "सुबह (9 AM - 1 PM)", "afternoon": "दोपहर (1 PM - 5 PM)", "evening": "शाम (5 PM - 9 PM)"},
    "ta": {"morning": "காலை (9 AM - 1 PM)", "afternoon": "மதியம் (1 PM - 5 PM)", "evening": "மாலை (5 PM - 9 PM)"},
}


def format_amount(cod_amount: float) -> str:
    val = float(cod_amount or 0.0)
    if val.is_integer():
        return f"₹{int(val)}"
    return f"₹{val:.2f}"


def _greeting_prefix(language: str, tone: str) -> str:
    """Zero PII: customer_name is intentionally never injected into messages or logs."""
    if tone == "concise":
        return ""
    if language == "hi":
        return "नमस्ते, "
    if language == "ta":
        return "வணக்கம், "
    if language == "hinglish":
        return "Namaste, "
    if tone == "formal":
        return "Hello, "
    return "Hi! "


def _attempt2_note(language: str, attempt_no: int) -> str:
    if int(attempt_no or 1) < 2:
        return ""
    if language == "hi":
        return " यह स्वतः वापसी (RTO) से पहले अंतिम प्रयास है।"
    if language == "ta":
        return " ஆர்டர் தானாக திரும்புவதற்கு முன் இது கடைசி முயற்சி."
    if language == "hinglish":
        return " Auto-return (RTO) se pehle yeh final attempt hai."
    return " This is the final attempt before automatic return (RTO)."


def opener_subtype(reason_code: str, courier_remark: str | None = None) -> str:
    """Split ADDRESS_ISSUE and CUSTOMER_REFUSED openers using courier_remark."""
    remark = (courier_remark or "").strip().lower()
    if reason_code == "ADDRESS_ISSUE":
        if "pincode" in remark or "pin code" in remark:
            return "ADDRESS_PINCODE"
        if "landmark" in remark or "locate" in remark:
            return "ADDRESS_LANDMARK"
        if "house" in remark or "incomplete" in remark or "missing" in remark:
            return "ADDRESS_HOUSE"
    if reason_code == "CUSTOMER_REFUSED":
        if not remark or "not ordered" in remark:
            return "REFUSED_NOT_ORDERED"
        return "REFUSED_DOOR"
    return reason_code


def render_opener(
    *,
    reason_code: str,
    language: str,
    brand_name: str,
    cod_amount: float,
    tone: str = "friendly",
    awb: str | None = None,
    attempt_no: int = 1,
    courier_remark: str | None = None,
) -> str:
    amt = format_amount(cod_amount)
    prefix = _greeting_prefix(language, tone)
    awb_tag = f" (AWB {awb[-4:]})" if awb and tone == "formal" else ""
    urgency = _attempt2_note(language, attempt_no)
    key = opener_subtype(reason_code, courier_remark)

    if language == "hi":
        bodies = {
            "CUSTOMER_NOT_REACHABLE": (
                f"आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) की डिलीवरी के लिए कॉल नहीं लग सका। "
                "कृपया बताएं कि हम किस दिन और समय (सुबह/दोपहर/शाम) दोबारा डिलीवरी करें?"
            ),
            "ADDRESS_ISSUE": (
                f"आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) का पता अधूरा या गलत होने से डिलीवरी नहीं हो सकी। "
                "कृपया पूरा पता, नज़दीकी लैंडमार्क और 6-अंकीय पिनकोड साझा करें।"
            ),
            "ADDRESS_PINCODE": (
                f"कूरियर ने आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) में पिनकोड मेल न खाने की जानकारी दी है। "
                "कृपया पूरा सही पता, नज़दीकी लैंडमार्क और सही 6-अंकीय पिनकोड साझा करें।"
            ),
            "ADDRESS_HOUSE": (
                f"आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) के पते में मकान/फ्लैट नंबर अधूरा था। "
                "कृपया पूरा पता (मकान/फ्लैट नंबर), नज़दीकी लैंडमार्क और 6-अंकीय पिनकोड साझा करें।"
            ),
            "ADDRESS_LANDMARK": (
                f"कूरियर आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) का पता नहीं ढूंढ सका, नज़दीकी लैंडमार्क चाहिए। "
                "कृपया पूरा पता, लैंडमार्क और 6-अंकीय पिनकोड साझा करें।"
            ),
            "FUTURE_DELIVERY_REQUESTED": (
                f"आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) की डिलीवरी आगे बढ़ाने का अनुरोध मिला है। "
                "कृपया अगले 3 दिनों में (रविवार छोड़कर) अपनी पसंदीदा तारीख और समय (सुबह/दोपहर/शाम) बताएं।"
            ),
            "REFUSED_NOT_ORDERED": (
                f"कूरियर ने बताया कि आपने {brand_name} ऑर्डर{awb_tag} (COD {amt}) ऑर्डर न करने की बात कही। "
                "क्या घर में किसी सदस्य ने इसे ऑर्डर किया हो सकता है? यदि चाहिए तो पसंदीदा समय बताएं, या रद्द/वापस (RTO) की पुष्टि करें।"
            ),
            "REFUSED_DOOR": (
                f"आपके {brand_name} ऑर्डर{awb_tag} (COD {amt}) की डिलीवरी दरवाजे पर अस्वीकार की गई। "
                "क्या आप दोबारा डिलीवरी स्लॉट बुक करना चाहते हैं, या ऑर्डर रद्द/वापस (RTO) की पुष्टि करें?"
            ),
            "COD_NOT_READY": (
                f"नकद राशि तैयार न होने से आपका {brand_name} ऑर्डर{awb_tag} (COD {amt}) डिलीवर नहीं हो सका। "
                "क्या आप ऑनलाइन/UPI से भुगतान करने के लिए लिंक चाहेंगे या नया डिलीवरी समय चुनेंगे?"
            ),
        }
        return prefix + bodies.get(key, bodies["CUSTOMER_NOT_REACHABLE"]) + urgency

    if language == "ta":
        bodies = {
            "CUSTOMER_NOT_REACHABLE": (
                f"உங்கள் {brand_name} ஆர்டர்{awb_tag} (COD {amt}) டெலிவரிக்காக அழைத்தபோது தொடர்பு கொள்ள முடியவில்லை. "
                "எந்த நாளில் மற்றும் எந்த நேரத்தில் (காலை/மதியம்/மாலை) மீண்டும் டெலிவரி செய்யலாம்?"
            ),
            "ADDRESS_ISSUE": (
                f"உங்கள் {brand_name} ஆர்டர்{awb_tag} (COD {amt}) முகவரி முழுமையற்றதாக இருந்ததால் டெலிவரி செய்ய முடியவில்லை. "
                "தயவுசெய்து முழு முகவரி, அருகிலுள்ள அடையாளம் (landmark) மற்றும் 6-இலக்க பின்கோடு அனுப்பவும்."
            ),
            "ADDRESS_PINCODE": (
                f"உங்கள் {brand_name} ஆர்டரில்{awb_tag} (COD {amt}) பின்கோடு பொருந்தவில்லை என கூரியர் குறித்துள்ளார். "
                "முழு முகவரி, அருகிலுள்ள அடையாளம் மற்றும் சரியான 6-இலக்க பின்கோடை பகிரவும்."
            ),
            "ADDRESS_HOUSE": (
                f"உங்கள் {brand_name} ஆர்டரின்{awb_tag} (COD {amt}) முகவரியில் வீடு/பிளாட் எண் இல்லை. "
                "முழு முகவரி (வீடு/பிளாட் எண்), அடையாளம் மற்றும் 6-இலக்க பின்கோடை பகிரவும்."
            ),
            "ADDRESS_LANDMARK": (
                f"உங்கள் {brand_name} ஆர்டரின்{awb_tag} (COD {amt}) முகவரியைக் கண்டறிய முடியவில்லை, அருகிலுள்ள அடையாளம் தேவை. "
                "முழு முகவரி, அடையாளம் மற்றும் 6-இலக்க பின்கோடை பகிரவும்."
            ),
            "FUTURE_DELIVERY_REQUESTED": (
                f"உங்கள் {brand_name} ஆர்டர்{awb_tag} (COD {amt}) டெலிவரியை ஒத்திவைக்கக் கோரியுள்ளீர்கள். "
                "அடுத்த 3 நாட்களில் (ஞாயிறு தவிர) எந்த நாள் மற்றும் நேரம் (காலை/மதியம்/மாலை) வசதியாக இருக்கும்?"
            ),
            "REFUSED_NOT_ORDERED": (
                f"இந்த {brand_name} ஆர்டரை{awb_tag} (COD {amt}) நீங்கள் போடவில்லை என கூரியர் குறித்துள்ளார். "
                "வீட்டில் யாரேனும் ஆர்டர் செய்திருக்கலாமா? மறு-டெலிவரி நேரம் கூறவும் அல்லது ரத்து/திருப்பி (RTO) அனுப்ப உறுதிப்படுத்தவும்."
            ),
            "REFUSED_DOOR": (
                f"உங்கள் {brand_name} ஆர்டர்{awb_tag} (COD {amt}) டெலிவரி வீட்டு வாசலில் நிராகரிக்கப்பட்டது. "
                "மறு-டெலிவரி நேரம் அமைக்கலாமா அல்லது ரத்து/திருப்பி (RTO) அனுப்ப உறுதிப்படுத்தவா?"
            ),
            "COD_NOT_READY": (
                f"ரொக்கப் பணம் தயாராக இல்லாததால் உங்கள் {brand_name} ஆர்டர்{awb_tag} (COD {amt}) டெலிவரி ஆகவில்லை. "
                "ஆன்லைன்/UPI மூலம் பணம் செலுத்த லிங்க் அனுப்பலாமா அல்லது புதிய டெலிவரி நேரம் அமைக்கலாமா?"
            ),
        }
        return prefix + bodies.get(key, bodies["CUSTOMER_NOT_REACHABLE"]) + urgency

    if language == "hinglish":
        bodies = {
            "CUSTOMER_NOT_REACHABLE": (
                f"Aapke {brand_name} order{awb_tag} (COD {amt}) ki delivery ke liye call connect nahi ho paaya. "
                "Kripya batayein hum agle 3 dino mein kis din aur slot (subah/dopahar/shaam) mein re-attempt karein?"
            ),
            "ADDRESS_ISSUE": (
                f"Aapke {brand_name} order{awb_tag} (COD {amt}) ka address incomplete/galat hone ke kaaran delivery nahi ho saki. "
                "Kripya apna poora address, landmark aur 6-digit pincode share karein."
            ),
            "ADDRESS_PINCODE": (
                f"Courier ne aapke {brand_name} order{awb_tag} (COD {amt}) mein pincode mismatch bataya hai. "
                "Kripya poora sahi address, landmark aur sahi 6-digit pincode share karein."
            ),
            "ADDRESS_HOUSE": (
                f"Aapke {brand_name} order{awb_tag} (COD {amt}) ke address mein house/flat number missing tha. "
                "Kripya poora address (house/flat number), landmark aur 6-digit pincode share karein."
            ),
            "ADDRESS_LANDMARK": (
                f"Courier aapke {brand_name} order{awb_tag} (COD {amt}) ka address dhoondh nahi paaya, landmark chahiye. "
                "Kripya poora address, paas ka landmark aur 6-digit pincode share karein."
            ),
            "FUTURE_DELIVERY_REQUESTED": (
                f"Aapke {brand_name} order{awb_tag} (COD {amt}) ki delivery baad mein karne ka request mila hai. "
                "Agle 3 dino mein (Sunday chhodkar) kaunsi date aur slot (subah/dopahar/shaam) sahi rahega?"
            ),
            "REFUSED_NOT_ORDERED": (
                f"Courier ne bataya ki aapne {brand_name} order{awb_tag} (COD {amt}) ke liye kaha ki aapne order nahi kiya. "
                "Kya ghar mein kisi aur ne order kiya ho sakta hai? Delivery chahiye toh slot batayein, warna cancel/return (RTO) confirm karein."
            ),
            "REFUSED_DOOR": (
                f"Aapke {brand_name} order{awb_tag} (COD {amt}) ki delivery door par refuse hui hai. "
                "Kya hum naya delivery slot schedule karein, ya order cancel/return (RTO) confirm karein?"
            ),
            "COD_NOT_READY": (
                f"Cash ready na hone ke kaaran aapka {brand_name} order{awb_tag} (COD {amt}) deliver nahi ho paaya. "
                "Kya aap online/UPI payment link chahenge ya naya delivery slot schedule karein?"
            ),
        }
        return prefix + bodies.get(key, bodies["CUSTOMER_NOT_REACHABLE"]) + urgency

    bodies = {
        "CUSTOMER_NOT_REACHABLE": (
            f"We tried delivering your {brand_name} order{awb_tag} (COD {amt}), but could not reach you. "
            "Please share your preferred delivery date (within 3 days, excluding Sunday) and slot (morning/afternoon/evening)."
        ),
        "ADDRESS_ISSUE": (
            f"Your {brand_name} order{awb_tag} (COD {amt}) could not be delivered due to an address/pincode issue. "
            "Please share your complete address, a nearby landmark, and your 6-digit pincode."
        ),
        "ADDRESS_PINCODE": (
            f"The courier flagged a pincode mismatch on your {brand_name} order{awb_tag} (COD {amt}). "
            "Please share your complete address, a nearby landmark, and the corrected 6-digit pincode."
        ),
        "ADDRESS_HOUSE": (
            f"Your {brand_name} order{awb_tag} (COD {amt}) could not be delivered because the house/flat number was missing. "
            "Please share your full address with house/flat number, a nearby landmark, and your 6-digit pincode."
        ),
        "ADDRESS_LANDMARK": (
            f"The courier could not locate your address for {brand_name} order{awb_tag} (COD {amt}) and needs a nearby landmark. "
            "Please share your complete address, a clear landmark, and your 6-digit pincode."
        ),
        "FUTURE_DELIVERY_REQUESTED": (
            f"Delivery for your {brand_name} order{awb_tag} (COD {amt}) was postponed as requested. "
            "Please confirm a preferred date (within 3 days, excluding Sunday) and slot (morning/afternoon/evening)."
        ),
        "REFUSED_NOT_ORDERED": (
            f"The courier noted your {brand_name} order{awb_tag} (COD {amt}) was reported as not ordered. "
            "Could a family member have placed this order? Share a preferred delivery slot, or confirm if we should cancel/return (RTO)."
        ),
        "REFUSED_DOOR": (
            f"Your {brand_name} order{awb_tag} (COD {amt}) was refused at the door. "
            "Would you like to schedule a fresh delivery slot, or confirm if we should cancel and return it (RTO)?"
        ),
        "COD_NOT_READY": (
            f"Your {brand_name} order{awb_tag} (COD {amt}) could not be delivered as cash was not ready. "
            "Would you like an online/UPI payment link to switch to prepaid, or schedule a new delivery slot?"
        ),
    }
    return prefix + bodies.get(key, bodies["CUSTOMER_NOT_REACHABLE"]) + urgency


def render_confirmation_prompt(
    *,
    action: str,
    language: str,
    pending: dict[str, Any],
    cod_amount: float,
    follow_up_reattempt: dict[str, str] | None = None,
) -> str:
    amt = format_amount(cod_amount)
    slot_map = SLOT_LABELS.get(language, SLOT_LABELS["en"])

    if action == "reattempt":
        iso_date = pending.get("date", "")
        slot_key = pending.get("slot", "evening")
        slot_text = slot_map.get(slot_key, slot_key)
        if language == "hi":
            return f"कृपया पुष्टि करें: क्या हम आपकी डिलीवरी {iso_date} को {slot_text} के स्लॉट में री-शेड्यूल करें?"
        if language == "ta":
            return f"தயவுசெய்து உறுதிப்படுத்தவும்: {iso_date} அன்று {slot_text} நேரத்தில் மறு-டெலிவரி அமைக்கலாமா?"
        if language == "hinglish":
            return f"Kripya confirm karein: kya hum aapki delivery {iso_date} ko {slot_text} slot mein schedule kar dein?"
        return f"Please confirm: should we reschedule your delivery for {iso_date} in the {slot_text} slot?"

    if action == "address_update":
        line1 = pending.get("line1", "")
        landmark = pending.get("landmark", "")
        pincode = pending.get("pincode", "")
        lm_part = f", {landmark}" if landmark else ""
        slot_extra = ""
        if follow_up_reattempt and follow_up_reattempt.get("date") and follow_up_reattempt.get("slot"):
            f_date = follow_up_reattempt["date"]
            f_slot = slot_map.get(follow_up_reattempt["slot"], follow_up_reattempt["slot"])
            if language == "hi":
                slot_extra = f" और डिलीवरी {f_date} ({f_slot}) के लिए शेड्यूल करें"
            elif language == "ta":
                slot_extra = f" மற்றும் {f_date} ({f_slot}) அன்று டெலிவரி அமைக்கலாமா"
            elif language == "hinglish":
                slot_extra = f" aur delivery {f_date} ({f_slot}) ke liye schedule karein"
            else:
                slot_extra = f" and reschedule delivery for {f_date} ({f_slot})"

        if language == "hi":
            return f"कृपया नया पता पुष्टि करें: {line1}{lm_part}, पिनकोड {pincode}{slot_extra}. क्या यह सही है?"
        if language == "ta":
            return f"தயவுசெய்து புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}{lm_part}, பின்கோடு {pincode}{slot_extra}. இது சரியா?"
        if language == "hinglish":
            return f"Kripya naya address confirm karein: {line1}{lm_part}, pincode {pincode}{slot_extra}. Kya yeh sahi hai?"
        return f"Please confirm your updated address: {line1}{lm_part}, pincode {pincode}{slot_extra}. Is this correct?"

    if action == "prepaid":
        if language == "hi":
            return f"कृपया पुष्टि करें: क्या हम आपके {amt} के COD ऑर्डर को ऑनलाइन/UPI प्रीपेड में बदलकर पेमेंट लिंक भेज दें?"
        if language == "ta":
            return f"தயவுசெய்து உறுதிப்படுத்தவும்: {amt} COD ஆர்டரை ஆன்லைன்/UPI ப்ரீபெய்டாக மாற்றி பேமெண்ட் லிங்க் அனுப்பலாமா?"
        if language == "hinglish":
            return f"Kripya confirm karein: kya hum aapke {amt} COD order ko prepaid mein switch karke UPI payment link bhej dein?"
        return f"Please confirm: should we switch your {amt} COD order to prepaid and send your online/UPI payment link?"

    if language == "hi":
        return "कृपया पुष्टि करें: क्या आप इस ऑर्डर को रद्द करके वापस (RTO) भेजना चाहते हैं?"
    if language == "ta":
        return "தயவுசெய்து உறுதிப்படுத்தவும்: இந்த ஆர்டரை ரத்து செய்து திருப்பி (RTO) அனுப்பலாமா?"
    if language == "hinglish":
        return "Kripya confirm karein: kya aap is order ko cancel karke wapas (RTO) bhejna chahte hain?"
    return "Please confirm: would you like us to cancel this order and return it to origin (RTO)?"


def render_success_message(
    *,
    action: str,
    language: str,
    pending: dict[str, Any],
    payment_link: str | None = None,
    follow_up_reattempt: dict[str, str] | None = None,
) -> str:
    slot_map = SLOT_LABELS.get(language, SLOT_LABELS["en"])
    if action == "reattempt":
        iso_date = pending.get("date", "")
        slot_text = slot_map.get(pending.get("slot", "evening"), "evening")
        if language == "hi":
            return f"धन्यवाद! आपकी डिलीवरी {iso_date} ({slot_text}) के लिए सफलतापूर्वक शेड्यूल कर दी गई है।"
        if language == "ta":
            return f"நன்றி! உங்கள் டெலிவரி {iso_date} ({slot_text}) அன்று வெற்றிகரமாக திட்டமிடப்பட்டுள்ளது."
        if language == "hinglish":
            return f"Dhanyawad! Aapki delivery {iso_date} ({slot_text}) ke liye successfully schedule ho gayi hai."
        return f"Thank you! Your delivery has been rescheduled for {iso_date} ({slot_text})."

    if action == "address_update":
        pincode = pending.get("pincode", "")
        slot_suffix = ""
        if follow_up_reattempt and follow_up_reattempt.get("date") and follow_up_reattempt.get("slot"):
            f_date = follow_up_reattempt["date"]
            f_slot = slot_map.get(follow_up_reattempt["slot"], follow_up_reattempt["slot"])
            if language == "hi":
                slot_suffix = f" डिलीवरी {f_date} ({f_slot}) के लिए शेड्यूल कर दी गई है।"
            elif language == "ta":
                slot_suffix = f" டெலிவரி {f_date} ({f_slot}) அன்று திட்டமிடப்பட்டுள்ளது."
            elif language == "hinglish":
                slot_suffix = f" Delivery {f_date} ({f_slot}) ke liye schedule kar di gayi hai."
            else:
                slot_suffix = f" Delivery has also been scheduled for {f_date} ({f_slot})."

        if language == "hi":
            return f"धन्यवाद! आपका पता (पिनकोड {pincode}) सफलतापूर्वक अपडेट कर दिया गया है।{slot_suffix}"
        if language == "ta":
            return f"நன்றி! உங்கள் முகவரி (பின்கோடு {pincode}) வெற்றிகரமாக புதுப்பிக்கப்பட்டது.{slot_suffix}"
        if language == "hinglish":
            return f"Dhanyawad! Aapka naya address (pincode {pincode}) successfully update ho gaya hai.{slot_suffix}"
        return f"Thank you! Your delivery address (pincode {pincode}) has been updated.{slot_suffix}"

    if action == "prepaid":
        if payment_link:
            if language == "hi":
                return f"धन्यवाद! आपका ऑर्डर प्रीपेड में बदल दिया गया है। कृपया इस लिंक से भुगतान करें: {payment_link}"
            if language == "ta":
                return f"நன்றி! உங்கள் ஆர்டர் ப்ரீபெய்டாக மாற்றப்பட்டது. இந்த லிங்க் மூலம் பணம் செலுத்தவும்: {payment_link}"
            if language == "hinglish":
                return f"Dhanyawad! Aapka order prepaid mein switch ho gaya hai. Kripya is link par pay karein: {payment_link}"
            return f"Thank you! Your order has been switched to prepaid. Please complete payment here: {payment_link}"
        if language == "hi":
            return "धन्यवाद! आपका ऑर्डर प्रीपेड में बदल दिया गया है। भुगतान लिंक शीघ्र ही भेजा जाएगा।"
        if language == "ta":
            return "நன்றி! உங்கள் ஆர்டர் ப்ரீபெய்டாக மாற்றப்பட்டது. பேமெண்ட் லிங்க் விரைவில் அனுப்பப்படும்."
        if language == "hinglish":
            return "Dhanyawad! Aapka order prepaid mein switch ho gaya hai. Payment link jaldi bhej diya jayega."
        return "Thank you! Your order has been switched to prepaid. Your payment link will be sent shortly."

    if language == "hi":
        return "ठीक है, आपका ऑर्डर रद्द कर दिया गया है और विक्रेता को वापस (RTO) भेजा जा रहा है।"
    if language == "ta":
        return "சரி, உங்கள் ஆர்டர் ரத்து செய்யப்பட்டு திரும்ப அனுப்ப (RTO) பதிவு செய்யப்பட்டுள்ளது."
    if language == "hinglish":
        return "Theek hai, aapka order cancel karke return (RTO) mark kar diya gaya hai."
    return "Understood. Your order has been cancelled and marked for return to origin (RTO)."


def render_invalid_pincode(language: str, pincode: str, *, unserviceable: bool = False) -> str:
    if unserviceable:
        if language == "hi":
            return f"माफ़ कीजिए, पिनकोड {pincode} पर अभी डिलीवरी सेवा उपलब्ध नहीं है। कृपया कोई अन्य मान्य 6-अंकीय पिनकोड बताएं या ऑर्डर वापस (RTO) करने के लिए कहें।"
        if language == "ta":
            return f"மன்னிக்கவும், {pincode} பின்கோடில் டெலிவரி சேவை இல்லை. வேறு சரியான 6-இலக்க பின்கோடை பகிரவும் அல்லது ஆர்டரை ரத்து செய்யச் சொல்லவும்."
        if language == "hinglish":
            return f"Maaf kijiye, pincode {pincode} abhi serviceable nahi hai. Kripya koi doosra 6-digit pincode share karein ya RTO confirm karein."
        return f"Sorry, pincode {pincode} is currently not serviceable. Please share an alternate serviceable 6-digit pincode, or let us know if you prefer to cancel (RTO)."

    if language == "hi":
        return f"पिनकोड {pincode} अमान्य है। कृपया सही 6-अंकीय भारतीय पिनकोड (जैसे 400021) भेजें।"
    if language == "ta":
        return f"பின்கோடு {pincode} தவறானது. தயவுசெய்து சரியான 6-இலக்க இந்திய பின்கோடை (எ.கா. 600020) அனுப்பவும்."
    if language == "hinglish":
        return f"Pincode {pincode} valid nahi hai (6 digits hona chahiye). Kripya sahi 6-digit pincode bhejein."
    return f"The pincode {pincode} is not valid. Please share a valid 6-digit Indian pincode (e.g., 560038)."


def render_invalid_date(language: str, error_reason: str, valid_dates: list[str]) -> str:
    dates_str = ", ".join(valid_dates) if valid_dates else "the next 3 days"
    if error_reason == "sunday":
        if language == "hi":
            return f"माफ़ कीजिए, रविवार को डिलीवरी उपलब्ध नहीं होती। कृपया इन उपलब्ध तारीखों में से चुनें: {dates_str}।"
        if language == "ta":
            return f"மன்னிக்கவும், ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. கிடைக்கும் தேதிகளில் ஒன்றைத் தேர்ந்தெடுக்கவும்: {dates_str}."
        if language == "hinglish":
            return f"Maaf kijiye, Sunday ko delivery nahi hoti hai. Kripya in dates mein se chunein: {dates_str}."
        return f"Sorry, deliveries are not available on Sundays. Please pick one of the available dates: {dates_str}."

    if error_reason == "past":
        if language == "hi":
            return f"माफ़ कीजिए, बीती हुई तारीख नहीं चुनी जा सकती। कृपया इन उपलब्ध तारीखों में से चुनें: {dates_str}।"
        if language == "ta":
            return f"மன்னிக்கவும், கடந்த தேதியைத் தேர்ந்தெடுக்க முடியாது. கிடைக்கும் தேதிகள்: {dates_str}."
        if language == "hinglish":
            return f"Maaf kijiye, purani date select nahi ho sakti. Kripya in dates mein se chunein: {dates_str}."
        return f"Sorry, we cannot schedule a past date. Please choose from these available dates: {dates_str}."

    if language == "hi":
        return f"माफ़ कीजिए, डिलीवरी केवल अगले 3 दिनों (रविवार छोड़कर) के भीतर ही शेड्यूल की जा सकती है। उपलब्ध तारीखें: {dates_str}।"
    if language == "ta":
        return f"மன்னிக்கவும், அடுத்த 3 நாட்களுக்குள் (ஞாயிறு தவிர) மட்டுமே டெலிவரி அமைக்க முடியும். கிடைக்கும் தேதிகள்: {dates_str}."
    if language == "hinglish":
        return f"Maaf kijiye, delivery sirf agle 3 dino ke andar (Sunday chhodkar) schedule ho sakti hai. Available dates: {dates_str}."
    return f"Sorry, we can only reschedule within the next 3 days (excluding Sundays). Available dates: {dates_str}."


def render_missing_field_prompt(language: str, action: str, missing: str) -> str:
    if action == "reattempt":
        if missing == "date":
            if language == "hi":
                return "कृपया अपनी पसंदीदा डिलीवरी तारीख बताएं (आज से अगले 3 दिनों में, रविवार छोड़कर)।"
            if language == "ta":
                return "தயவுசெய்து எந்த நாளில் டெலிவரி வேண்டும் எனக் கூறவும் (அடுத்த 3 நாட்களில், ஞாயிறு தவிர)."
            if language == "hinglish":
                return "Kripya batayein kis date ko delivery chahiye (aaj se agle 3 dino mein, Sunday chhodkar)?"
            return "Could you please share which date works best for delivery (within the next 3 days, excluding Sunday)?"
        if language == "hi":
            return "कृपया अपना पसंदीदा समय स्लॉट बताएं: सुबह, दोपहर या शाम?"
        if language == "ta":
            return "தயவுசெய்து வசதியான நேரத்தைத் தேர்ந்தெடுக்கவும்: காலை, மதியம் அல்லது மாலை?"
        if language == "hinglish":
            return "Kripya apna preferred slot batayein: subah, dopahar, ya shaam?"
        return "Which delivery slot would you prefer: morning, afternoon, or evening?"

    if missing == "pincode":
        if language == "hi":
            return "कृपया अपने पते का सही 6-अंकीय पिनकोड साझा करें।"
        if language == "ta":
            return "தயவுசெய்து உங்கள் முகவரியின் சரியான 6-இலக்க பின்கோடை பகிரவும்."
        if language == "hinglish":
            return "Kripya apne address ka sahi 6-digit pincode share karein."
        return "Could you please share the 6-digit pincode for your delivery address?"

    if missing == "landmark":
        if language == "hi":
            return "धन्यवाद! डिलीवरी में आसानी के लिए क्या आप कोई नज़दीकी लैंडमार्क बता सकते हैं? (नहीं है तो 'कोई लैंडमार्क नहीं' लिखें)"
        if language == "ta":
            return "நன்றி! எளிதாக கண்டறிய அருகிலுள்ள அடையாளம் (landmark) ஏதேனும் உள்ளதா? (இல்லையெனில் 'அடையாளம் இல்லை' எனப் பதிலளிக்கலாம்)"
        if language == "hinglish":
            return "Dhanyawad! Kya aap koi paas ka landmark bata sakte hain? (Nahi hai toh 'no landmark' likh dein)"
        return "Thanks! Could you share a nearby landmark for this address? (Reply 'no landmark' if there isn't one.)"

    if language == "hi":
        return "कृपया पूरा पता (मकान/फ्लैट नंबर, गली/सेक्टर) और नज़दीकी लैंडमार्क साझा करें।"
    if language == "ta":
        return "தயவுசெய்து முழு முகவரியையும் (வீடு/பிளாட் எண், தெரு) அருகிலுள்ள அடையாளத்தையும் பகிரவும்."
    if language == "hinglish":
        return "Kripya apna poora address (house/flat number, street) aur landmark share karein."
    return "Could you please share your complete street/house address along with a nearby landmark?"


def render_brand_disallowed(language: str, action: str, allowed_actions: list[str]) -> str:
    alt_str = ", ".join(allowed_actions) if allowed_actions else "reattempt"
    if language == "hi":
        return f"माफ़ कीजिए, इस ब्रांड के लिए '{action}' विकल्प उपलब्ध नहीं है। उपलब्ध विकल्प: {alt_str}। कृपया बताएं आप क्या चुनना चाहेंगे?"
    if language == "ta":
        return f"மன்னிக்கவும், இந்த பிராண்டிற்கு '{action}' வசதி இல்லை. கிடைக்கும் விருப்பங்கள்: {alt_str}. எதைத் தொடரலாம்?"
    if language == "hinglish":
        return f"Maaf kijiye, is brand ke liye '{action}' option available nahi hai. Available options: {alt_str}. Aap kya choose karna chahenge?"
    return f"Sorry, the '{action}' option is not enabled for this brand. Available options are: {alt_str}. How would you like to proceed?"


def render_opt_out_ack(language: str) -> str:
    if language == "hi":
        return "आपको ऑप्ट-आउट कर दिया गया है। अब आपको कोई ऑटोमेटेड संदेश नहीं भेजा जाएगा।"
    if language == "ta":
        return "நீங்கள் விருப்ப விலக்கு செய்யப்பட்டுள்ளீர்கள். இனி தானியங்கி செய்திகள் அனுப்பப்படாது."
    if language == "hinglish":
        return "Aapko opt-out kar diya gaya hai. Ab aapko koi automated messages nahi aayenge."
    return "You have been opted out. You will not receive any further automated messages from us."


def render_abuse_close(language: str) -> str:
    if language == "hi":
        return "आपकी असुविधा के लिए खेद है। हम इस चैट को यहीं बंद कर रहे हैं; अधिक सहायता के लिए हमारी सपोर्ट टीम आपसे संपर्क करेगी।"
    if language == "ta":
        return "உங்கள் சிரமத்திற்கு வருந்துகிறோம். இந்த உரையாடலை இத்துடன் முடிக்கிறோம்; எங்கள் ஆதரவு குழு உங்களைத் தொடர்பு கொள்ளும்."
    if language == "hinglish":
        return "Aapki asuvidha ke liye khed hai. Hum yeh chat yahin close kar rahe hain; aage ki madad ke liye hamari support team sampark karegi."
    return "We apologize for the inconvenience. We are closing this conversation now, and our support team is available if you need further help."


def render_redirect(language: str, brand_name: str, cod_amount: float) -> str:
    amt = format_amount(cod_amount)
    if language == "hi":
        return (
            f"मैं केवल आपके {brand_name} ऑर्डर (COD {amt}) की डिलीवरी में सहायता कर सकता हूँ। "
            "कृपया बताएं कि क्या आप डिलीवरी री-शेड्यूल करना, पता बदलना, या ऑर्डर रद्द करना चाहते हैं?"
        )
    if language == "ta":
        return (
            f"உங்கள் {brand_name} ஆர்டர் (COD {amt}) டெலிவரிக்கு மட்டுமே என்னால் உதவ முடியும். "
            "மறு-டெலிவரி நேரம் அமைக்க வேண்டுமா, முகவரி மாற்ற வேண்டுமா, அல்லது ரத்து செய்ய வேண்டுமா?"
        )
    if language == "hinglish":
        return (
            f"Main sirf aapke {brand_name} order (COD {amt}) ki delivery mein madad kar sakta hoon. "
            "Kripya batayein kya aap re-delivery schedule karna, address update karna, ya order cancel karna chahte hain?"
        )
    return (
        f"I can only assist with your {brand_name} delivery (COD {amt}). "
        "Would you like to reschedule delivery, update your address, switch to prepaid, or cancel?"
    )


def render_clarify(language: str, brand_name: str, cod_amount: float, *, mild_frustration: bool = False) -> str:
    amt = format_amount(cod_amount)
    if language == "hi":
        ack = "असुविधा के लिए माफ़ी चाहते हैं। " if mild_frustration else ""
        return (
            f"{ack}आपके {brand_name} ऑर्डर (COD {amt}) के लिए कृपया बताएं: "
            "क्या आप नया डिलीवरी स्लॉट (सुबह/दोपहर/शाम), पता अपडेट, प्रीपेड लिंक, या ऑर्डर रद्द करना चाहते हैं?"
        )
    if language == "ta":
        ack = "சிரமத்திற்கு வருந்துகிறோம். " if mild_frustration else ""
        return (
            f"{ack}உங்கள் {brand_name} ஆர்டருக்கு (COD {amt}) புதிய டெலிவரி நேரம், முகவரி மாற்றம், "
            "ஆன்லைன் பேமெண்ட் அல்லது ரத்து செய்ய வேண்டுமா எனத் தெரிவிக்கவும்."
        )
    if language == "hinglish":
        ack = "Asuvidha ke liye maafi chahte hain. " if mild_frustration else ""
        return (
            f"{ack}Aapke {brand_name} order (COD {amt}) ke liye kripya batayein: "
            "kya aap naya delivery slot, address update, online payment link, ya cancellation chahte hain?"
        )
    ack = "We apologize for the inconvenience. " if mild_frustration else ""
    return (
        f"{ack}For your {brand_name} order (COD {amt}), please let us know if you would like to "
        "reschedule delivery, update your address, switch to prepaid, or cancel the order."
    )


def render_reminder(language: str, brand_name: str, cod_amount: float) -> str:
    amt = format_amount(cod_amount)
    if language == "hi":
        return (
            f"रिमाइंडर: आपके {brand_name} ऑर्डर (COD {amt}) की डिलीवरी प्रतीक्षारत है। "
            "कृपया अपना पसंदीदा डिलीवरी स्लॉट या पता साझा करें।"
        )
    if language == "ta":
        return (
            f"நினைவூட்டல்: உங்கள் {brand_name} ஆர்டர் (COD {amt}) டெலிவரிக்குக் காத்திருக்கிறது. "
            "தயவுசெய்து உங்கள் விருப்பமான டெலிவரி நேரம் அல்லது முகவரியை பகிரவும்."
        )
    if language == "hinglish":
        return (
            f"Reminder: Aapke {brand_name} order (COD {amt}) ki delivery pending hai. "
            "Kripya apna preferred delivery slot ya address update share karein."
        )
    return (
        f"Friendly reminder: Your {brand_name} order (COD {amt}) is awaiting your delivery preference. "
        "Please reply with your preferred slot, updated address, or cancellation request."
    )


def render_mild_frustration_prefix(language: str) -> str:
    if language == "hi":
        return "डिलीवरी में हुई असुविधा के लिए हम क्षमा चाहते हैं। "
    if language == "ta":
        return "டெலிவரியில் ஏற்பட்ட சிரமத்திற்கு மன்னிக்கவும். "
    if language == "hinglish":
        return "Delivery mein hui asuvidha ke liye hum maafi chahte hain. "
    return "We apologize for the inconvenience with your delivery. "


def render_already_resolved(language: str, state: str) -> str:
    _ = state
    if language == "hi":
        return "आपकी डिलीवरी का अनुरोध पहले ही कन्फ़र्म और अपडेट किया जा चुका है। धन्यवाद!"
    if language == "ta":
        return "உங்கள் டெலிவரி கோரிக்கை ஏற்கனவே உறுதிப்படுத்தப்பட்டு புதுப்பிக்கப்பட்டுள்ளது. நன்றி!"
    if language == "hinglish":
        return "Aapki delivery request pehle hi confirm aur update ho chuki hai. Dhanyawad!"
    return "Your delivery request has already been confirmed and updated. Thank you!"


def render_human_escalation(language: str) -> str:
    if language == "hi":
        return "मैं आपका मामला हमारी सपोर्ट टीम को सौंप रहा हूँ। वे जल्द ही आपसे संपर्क करेंगे।"
    if language == "ta":
        return "உங்கள் கோரிக்கையை எங்கள் ஆதரவு குழுவிடம் ஒப்படைத்துள்ளோம். விரைவில் உங்களைத் தொடர்பு கொள்வார்கள்."
    if language == "hinglish":
        return "Main aapki request hamari support team ko transfer kar raha hoon. Woh jaldi aapse sampark karenge."
    return "I am connecting you with our support team now. An operations specialist will follow up shortly."


def render_already_paid(language: str) -> str:
    """Acknowledge prior payment safely — never sends a new payment link, flags Ops to verify."""
    if language == "hi":
        return "यह बताने के लिए धन्यवाद कि आप पहले ही भुगतान कर चुके हैं। मैं नया पेमेंट लिंक नहीं भेज रहा हूँ — मैंने इसे हमारी सपोर्ट/ऑपरेशंस टीम को सत्यापित करने के लिए सौंप दिया है।"
    if language == "ta":
        return "நீங்கள் ஏற்கனவே பணம் செலுத்திவிட்டதைத் தெரிவித்ததற்கு நன்றி. நான் புதிய பேமெண்ட் லிங்க் அனுப்ப மாட்டேன் — இதை சரிபார்க்க எங்கள் ஆதரவு/ஆபரேஷன்ஸ் குழுவிடம் ஒப்படைத்துள்ளோம்."
    if language == "hinglish":
        return "Batane ke liye dhanyawad ki aapne payment pehle hi kar diya hai. Main naya payment link nahi bhej raha hoon — maine ise hamari support/ops team ko verify karne ke liye flag kar diya hai."
    return "Thanks for letting us know you already paid. I won't send another payment link — I've flagged this for our operations team to verify the payment and confirm your delivery."


def render_ambiguous_tms_escalation(language: str) -> str:
    if language == "hi":
        return "आपके अपडेट की स्थिति अभी सत्यापित नहीं हो सकी। दोहरी बुकिंग से बचने के लिए हमारी सपोर्ट टीम इसे जाँचकर आपसे संपर्क करेगी।"
    if language == "ta":
        return "உங்கள் மாற்றத்தின் நிலையை இப்போது சரிபார்க்க முடியவில்லை. இரட்டைப் பதிவைத் தவிர்க்க எங்கள் ஆதரவு குழு உங்களைத் தொடர்பு கொள்ளும்."
    if language == "hinglish":
        return "Aapke update ka status abhi verify nahi ho paaya. Double-booking se bachne ke liye hamari support team ise check karke confirm karegi."
    return "We could not verify your delivery update status right now. To avoid a duplicate booking, our operations team will check and confirm shortly."
