package com.foldharness.app.harness

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.net.HttpURLConnection
import java.net.InetAddress
import java.net.URI
import java.net.URL
import java.net.URLDecoder
import java.net.URLEncoder
import java.util.Locale
import kotlin.math.roundToInt

data class WebLookupResult(
    val ok: Boolean,
    val text: String,
    val source: String = "",
    val place: String = "",
    val ask: String = ""
)

/**
 * 1:1 Kotlin port of Freefall PC's `src/freefall/agent/web.py`.
 *
 * Looks up live facts (weather via open-meteo.com, news via Google News RSS, general facts via
 * DuckDuckGo HTML) ONLY when the model emits `lookup` and the user has enabled Web Lookup.
 * Sends ONLY the search words — never screen text, never private details (emails/cards/keys),
 * and blocks local/private IPs to prevent SSRF.
 */
object WebLookupEngine {

    private val json = Json { ignoreUnknownKeys = true; isLenient = true }

    private val WEATHER_RE = Regex(
        """\b(weather|forecast|temperature|rain(?:ing)?|snow(?:ing)?|umbrella|humid|windy?)\b""",
        RegexOption.IGNORE_CASE
    )
    private val NEWS_RE = Regex(
        """\b(news|headlines?|latest|today|tonight|yesterday|last night|this (?:morning|week|weekend)|score|won|win|game|match|election|breaking|announced|released?)\b""",
        RegexOption.IGNORE_CASE
    )
    private val NEWS_NOISE = Regex(
        """\b(?:what|whats|is|are|in|the|any|news|headlines?|latest|top|stories|story|today|tonight|yesterday|this|morning|week|right|now|happening|going|on|world|breaking|me|tell|about|give|recent|current|s|for|big)\b""",
        RegexOption.IGNORE_CASE
    )
    private val PRIVATE_RE = Regex(
        """[\w.+-]+@[\w-]+\.\w+|(?:\d[ -]?){9,}|\b(?:sk|pk|ghp|xox[bp])[-_]\w{8,}|\b(?=\w*\d)(?=\w*[a-z])(?=\w*[A-Z])\w{20,}\b"""
    )
    private val PLACE_NOISE = Regex(
        """\b(?:what|what's|whats|is|the|weather|forecast|temperature|like|in|for|at|near|today|tomorrow|tonight|now|right|current|currently|this|week|weekend|will|it|rain|raining|snow|snowing|be|going|to|do|i|need|an|umbrella|outside|here|me|my|area|local|how|hot|cold|humid|wind|windy|and|a|please|get|check|city|location)\b""",
        RegexOption.IGNORE_CASE
    )

    private val WEATHER_CODES = mapOf(
        0 to "clear", 1 to "mostly clear", 2 to "partly cloudy", 3 to "overcast",
        45 to "foggy", 48 to "icy fog", 51 to "light drizzle", 53 to "drizzle",
        55 to "heavy drizzle", 56 to "freezing drizzle", 57 to "freezing drizzle",
        61 to "light rain", 63 to "rain", 65 to "heavy rain",
        66 to "freezing rain", 67 to "freezing rain", 71 to "light snow",
        73 to "snow", 75 to "heavy snow", 77 to "snow grains", 80 to "light showers",
        81 to "showers", 82 to "heavy showers", 85 to "snow showers", 86 to "heavy snow showers",
        95 to "thunderstorms", 96 to "thunderstorms with hail", 99 to "thunderstorms with hail"
    )

    private val FAHRENHEIT_COUNTRIES = setOf("US", "LR", "BS", "KY", "PW", "FM", "MH")

    fun isPrivate(query: String): Boolean = PRIVATE_RE.containsMatchIn(query)

    fun isWeather(text: String): Boolean = WEATHER_RE.containsMatchIn(text)

    fun newsTopic(query: String): String {
        val cleaned = query.lowercase(Locale.US)
            .replace("'s", "")
            .replace(Regex("""[^\w\s]"""), " ")
        return NEWS_NOISE.replace(cleaned, " ").trim().replace(Regex("""\s+"""), " ")
    }

    suspend fun lookUp(rawQuery: String, homePlace: String = ""): WebLookupResult = withContext(Dispatchers.IO) {
        val query = rawQuery.trim().replace(Regex("""\s+"""), " ").take(160)
        if (query.isBlank()) {
            return@withContext WebLookupResult(false, "The lookup had no question in it.")
        }
        if (isPrivate(query)) {
            return@withContext WebLookupResult(
                false,
                "That contains private details, so it was not sent to a search engine. Answer without looking it up."
            )
        }
        runCatching {
            if (isWeather(query)) {
                fetchWeather(query, homePlace)
            } else {
                fetchWebOrNews(query)
            }
        }.getOrElse {
            WebLookupResult(false, "The web could not be reached. Tell the user you could not look it up right now.")
        }
    }

    private fun fetchWeather(query: String, home: String): WebLookupResult {
        val cleaned = query.replace(Regex("""[^\w\s,.'-]"""), " ")
        val named = PLACE_NOISE.replace(cleaned, " ")
            .trim()
            .replace(Regex("""\s+"""), " ")
            .trim(' ', ',', '.', '\'', '-')
        val place = named.ifBlank { home.trim() }
        if (place.isBlank()) {
            return WebLookupResult(false, "No town is known yet.", ask = "Which town should I check?")
        }
        var city = place.substringBefore(",").trim()
        var region = if ("," in place) place.substringAfter(",").trim() else ""

        var results = geocode(city)
        if (results.isEmpty() && " " in city) {
            region = city.substringAfterLast(" ")
            city = city.substringBeforeLast(" ")
            results = geocode(city)
        }
        if (results.isEmpty()) {
            return WebLookupResult(
                false,
                "No town called \"$place\" was found.",
                ask = "I couldn't find a town called $place. Which town should I check?"
            )
        }

        val best = if (region.isNotBlank()) {
            val low = region.lowercase(Locale.US).trim('.', ' ')
            results.firstOrNull { f ->
                val admin1 = f["admin1"]?.jsonPrimitive?.content.orEmpty()
                val country = f["country"]?.jsonPrimitive?.content.orEmpty()
                val code = f["country_code"]?.jsonPrimitive?.content.orEmpty()
                val hay = "$admin1 $country $code".lowercase(Locale.US)
                val initials = admin1.split(" ").filter { it.isNotBlank() }.map { it.first() }.joinToString("").lowercase(Locale.US)
                low in hay || low == initials || admin1.lowercase(Locale.US).startsWith(low)
            } ?: results.first()
        } else {
            results.first()
        }

        val lat = best["latitude"]?.jsonPrimitive?.doubleOrNull ?: return WebLookupResult(false, "Weather coordinates missing.")
        val lon = best["longitude"]?.jsonPrimitive?.doubleOrNull ?: return WebLookupResult(false, "Weather coordinates missing.")
        val countryCode = best["country_code"]?.jsonPrimitive?.content.orEmpty()
        val fahrenheit = countryCode in FAHRENHEIT_COUNTRIES
        val tempUnit = if (fahrenheit) "fahrenheit" else "celsius"
        val windUnit = if (fahrenheit) "mph" else "kmh"
        val unitLabel = if (fahrenheit) "F" else "C"

        val forecastUrl = "https://api.open-meteo.com/v1/forecast?latitude=$lat&longitude=$lon&timezone=auto&forecast_days=4" +
            "&current=temperature_2m,apparent_temperature,weather_code,wind_speed_10m" +
            "&daily=weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max" +
            "&temperature_unit=$tempUnit&wind_speed_unit=$windUnit"

        val raw = httpGet(forecastUrl) ?: return WebLookupResult(false, "Could not fetch forecast.")
        val root = json.parseToJsonElement(raw).jsonObject
        val now = root["current"]?.jsonObject ?: return WebLookupResult(false, "Forecast payload incomplete.")
        val daily = root["daily"]?.jsonObject ?: return WebLookupResult(false, "Daily forecast payload incomplete.")

        val name = best["name"]?.jsonPrimitive?.content.orEmpty()
        val admin1 = best["admin1"]?.jsonPrimitive?.content.orEmpty()
        val label = listOf(name, admin1).filter { it.isNotBlank() }.distinct().joinToString(", ")

        val tempNow = now["temperature_2m"]?.jsonPrimitive?.doubleOrNull?.roundToInt() ?: 0
        val feelsNow = now["apparent_temperature"]?.jsonPrimitive?.doubleOrNull?.roundToInt() ?: tempNow
        val codeNow = now["weather_code"]?.jsonPrimitive?.intOrNull ?: -1
        val windNow = now["wind_speed_10m"]?.jsonPrimitive?.doubleOrNull?.roundToInt() ?: 0

        val lines = mutableListOf(
            "Now in $label: ${tempNow}°$unitLabel, feels like ${feelsNow}°$unitLabel, " +
                "${WEATHER_CODES[codeNow] ?: "unsettled"}, wind $windNow ${if (fahrenheit) "mph" else "km/h"}."
        )
        val dates = daily["time"]?.jsonArray.orEmpty()
        val codes = daily["weather_code"]?.jsonArray.orEmpty()
        val highs = daily["temperature_2m_max"]?.jsonArray.orEmpty()
        val lows = daily["temperature_2m_min"]?.jsonArray.orEmpty()
        val precips = daily["precipitation_probability_max"]?.jsonArray.orEmpty()

        for (i in dates.indices.take(3)) {
            val dayName = when (i) {
                0 -> "Today"
                1 -> "Tomorrow"
                else -> dates[i].jsonPrimitive.content
            }
            val c = codes.getOrNull(i)?.jsonPrimitive?.intOrNull ?: -1
            val hi = highs.getOrNull(i)?.jsonPrimitive?.doubleOrNull?.roundToInt() ?: 0
            val lo = lows.getOrNull(i)?.jsonPrimitive?.doubleOrNull?.roundToInt() ?: 0
            val rain = precips.getOrNull(i)?.jsonPrimitive?.intOrNull ?: 0
            lines += "$dayName: ${WEATHER_CODES[c] ?: "unsettled"}, high $hi, low $lo, $rain% chance of rain or snow."
        }
        return WebLookupResult(ok = true, text = lines.joinToString("\n"), source = "open-meteo.com", place = label)
    }

    private fun geocode(city: String): List<kotlinx.serialization.json.JsonObject> {
        val enc = URLEncoder.encode(city, "UTF-8")
        val raw = httpGet("https://geocoding-api.open-meteo.com/v1/search?name=$enc&count=10") ?: return emptyList()
        val obj = runCatching { json.parseToJsonElement(raw).jsonObject }.getOrNull() ?: return emptyList()
        return obj["results"]?.jsonArray?.mapNotNull { runCatching { it.jsonObject }.getOrNull() }.orEmpty()
    }

    private fun fetchWebOrNews(query: String): WebLookupResult {
        val isNews = NEWS_RE.containsMatchIn(query)
        val heads = if (isNews) fetchHeadlines(query) else emptyList()
        if (isNews && newsTopic(query).isBlank() && heads.isNotEmpty()) {
            return WebLookupResult(
                ok = true,
                text = heads.joinToString("\n") { "Top story: $it" },
                source = "news.google.com"
            )
        }
        val ddgHtml = httpPostForm("https://html.duckduckgo.com/html/", mapOf("q" to query)).orEmpty()
        val results = parseDdgResults(ddgHtml, limit = 4)
        if (results.isEmpty() && heads.isEmpty()) {
            return WebLookupResult(
                false,
                "Nothing useful came back. Tell the user, or open a browser search with open_url if they want to look themselves."
            )
        }
        val lines = mutableListOf<String>()
        heads.forEach { lines += "Headline: $it" }
        results.forEach { (title, url, snippet) ->
            val host = runCatching { URI(url).host.orEmpty().removePrefix("www.") }.getOrDefault("")
            lines += "$host: $title. $snippet"
        }
        val source = results.firstOrNull()?.second?.let { u ->
            runCatching { URI(u).host.orEmpty().removePrefix("www.") }.getOrDefault("")
        }.orEmpty().ifBlank { "news.google.com" }
        return WebLookupResult(ok = true, text = lines.joinToString("\n").take(2600), source = source)
    }

    private fun fetchHeadlines(query: String): List<String> {
        val topic = newsTopic(query)
        val url = if (topic.isNotBlank()) {
            "https://news.google.com/rss/search?q=${URLEncoder.encode(topic, "UTF-8")}&hl=en-US&gl=US&ceid=US:en"
        } else {
            "https://news.google.com/rss?hl=en-US&gl=US&ceid=US:en"
        }
        val xml = httpGet(url) ?: return emptyList()
        val itemRegex = Regex("""<item>(.*?)</item>""", setOf(RegexOption.DOT_MATCHES_ALL, RegexOption.IGNORE_CASE))
        val titleRegex = Regex("""<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>""", RegexOption.DOT_MATCHES_ALL)
        val dateRegex = Regex("""<pubDate>(.*?)</pubDate>""", RegexOption.DOT_MATCHES_ALL)
        return itemRegex.findAll(xml).take(5).mapNotNull { match ->
            val block = match.groupValues[1]
            val title = stripHtml(titleRegex.find(block)?.groupValues?.getOrNull(1).orEmpty()).take(150)
            if (title.isBlank()) return@mapNotNull null
            val date = dateRegex.find(block)?.groupValues?.getOrNull(1).orEmpty()
            val shortDate = if (date.length >= 16) date.substring(5, 16) else date.take(16)
            if (shortDate.isNotBlank()) "$title ($shortDate)" else title
        }.toList()
    }

    internal fun parseDdgResults(page: String, limit: Int = 5): List<Triple<String, String, String>> {
        if (page.isBlank()) return emptyList()
        val out = mutableListOf<Triple<String, String, String>>()
        val blocks = page.split("class=\"result__a\"")
        val linkRe = Regex("""\s+href="([^"]+)"[^>]*>(.*?)</a>""", RegexOption.DOT_MATCHES_ALL)
        val snipRe = Regex("""class="result__snippet"[^>]*>(.*?)</(?:a|div|span)>""", RegexOption.DOT_MATCHES_ALL)
        for (block in blocks.drop(1)) {
            val link = linkRe.find(block) ?: continue
            var url = unescapeHtml(link.groupValues[1])
            if ("uddg=" in url) {
                val encoded = url.substringAfter("uddg=").substringBefore("&")
                url = runCatching { URLDecoder.decode(encoded, "UTF-8") }.getOrDefault(url)
            }
            if (!url.startsWith("http://") && !url.startsWith("https://")) continue
            if ("duckduckgo.com/y.js" in url) continue
            val title = stripHtml(link.groupValues[2]).take(120)
            val snip = snipRe.find(block)?.groupValues?.getOrNull(1)?.let { stripHtml(it).take(280) }.orEmpty()
            out += Triple(title, url, snip)
            if (out.size >= limit) break
        }
        return out
    }

    internal fun isPublicHost(urlStr: String): Boolean {
        val host = runCatching { URI(urlStr).host }.getOrNull().orEmpty()
        if (host.isBlank()) return false
        return runCatching {
            val addrs = InetAddress.getAllByName(host)
            addrs.isNotEmpty() && addrs.all { addr ->
                !addr.isAnyLocalAddress &&
                    !addr.isLoopbackAddress &&
                    !addr.isLinkLocalAddress &&
                    !addr.isSiteLocalAddress &&
                    !addr.isMulticastAddress
            }
        }.getOrDefault(false)
    }

    private fun httpGet(urlStr: String): String? {
        if (!isPublicHost(urlStr)) return null
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            connectTimeout = 3500
            readTimeout = 4500
            instanceFollowRedirects = true
            setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 15) Freefall/1.0")
            setRequestProperty("Accept-Language", "en-US,en;q=0.8")
        }
        return try {
            if (conn.responseCode in 200..299) {
                conn.inputStream.bufferedReader().use { it.readText().take(400_000) }
            } else null
        } finally {
            conn.disconnect()
        }
    }

    private fun httpPostForm(urlStr: String, form: Map<String, String>): String? {
        if (!isPublicHost(urlStr)) return null
        val body = form.entries.joinToString("&") { (k, v) ->
            "${URLEncoder.encode(k, "UTF-8")}=${URLEncoder.encode(v, "UTF-8")}"
        }
        val conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"
            doOutput = true
            connectTimeout = 3500
            readTimeout = 4500
            setRequestProperty("User-Agent", "Mozilla/5.0 (Linux; Android 15) Freefall/1.0")
            setRequestProperty("Content-Type", "application/x-www-form-urlencoded")
            setRequestProperty("Accept-Language", "en-US,en;q=0.8")
        }
        return try {
            conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            if (conn.responseCode in 200..299) {
                conn.inputStream.bufferedReader().use { it.readText().take(400_000) }
            } else null
        } finally {
            conn.disconnect()
        }
    }

    private fun stripHtml(fragment: String): String =
        unescapeHtml(fragment.replace(Regex("""<[^>]+>"""), " "))
            .trim()
            .replace(Regex("""\s+"""), " ")

    private fun unescapeHtml(s: String): String = s
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&#39;", "'")
        .replace("&apos;", "'")
        .replace("&nbsp;", " ")
}
