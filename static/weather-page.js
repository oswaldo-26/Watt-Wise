const weatherPlannerButton=document.getElementById('weatherPlannerButton');
const weatherPlannerStatus=document.getElementById('weatherPlannerStatus');

if(weatherPlannerButton&&weatherPlannerStatus){
  const weatherFields={
    currentCard:document.getElementById('weatherCurrentCard'),
    forecastPanel:document.getElementById('weatherForecastPanel'),
    forecastGrid:document.getElementById('weatherForecastGrid'),
    currentIcon:document.getElementById('weatherCurrentIcon'),
    currentTemperature:document.getElementById('weatherCurrentTemperature'),
    currentCondition:document.getElementById('weatherCurrentCondition'),
    currentFeelsLike:document.getElementById('weatherCurrentFeelsLike'),
    currentHumidity:document.getElementById('weatherCurrentHumidity'),
    hotSummary:document.getElementById('weatherHotSummary')
  };
  const weatherDescriptions={
    0:'Clear sky',1:'Mainly clear',2:'Partly cloudy',3:'Overcast',45:'Fog',48:'Depositing rime fog',
    51:'Light drizzle',53:'Moderate drizzle',55:'Dense drizzle',56:'Freezing drizzle',
    57:'Dense freezing drizzle',61:'Light rain',63:'Moderate rain',65:'Heavy rain',
    66:'Freezing rain',67:'Heavy freezing rain',71:'Light snow',73:'Moderate snow',
    75:'Heavy snow',77:'Snow grains',80:'Light rain showers',81:'Moderate rain showers',
    82:'Violent rain showers',85:'Light snow showers',86:'Heavy snow showers',95:'Thunderstorm',
    96:'Thunderstorm with hail',99:'Thunderstorm with heavy hail'
  };
  const weatherIcons={
    0:'☀️',1:'🌤️',2:'⛅',3:'☁️',45:'🌫️',48:'🌫️',51:'🌦️',53:'🌦️',55:'🌧️',
    56:'🌧️',57:'🌧️',61:'🌧️',63:'🌧️',65:'🌧️',66:'🌧️',67:'🌧️',71:'❄️',
    73:'❄️',75:'❄️',77:'❄️',80:'🌦️',81:'🌧️',82:'🌧️',85:'🌨️',86:'🌨️',
    95:'⛈️',96:'⛈️',99:'⛈️'
  };

  function showStatus(message,state){
    weatherPlannerStatus.textContent=message;
    weatherPlannerStatus.dataset.state=state;
  }

  function requestLocation(){
    return new Promise((resolve,reject)=>{
      if(!navigator.geolocation){
        reject(new Error('Location access is not available in this browser.'));
        return;
      }
      navigator.geolocation.getCurrentPosition(resolve,error=>{
        const messages={
          1:'Location permission was denied. Allow location access in your browser and try again.',
          2:'Your location could not be determined. Check your device location settings and try again.',
          3:'The location request timed out. Please try again.'
        };
        reject(new Error(messages[error.code]||'Could not get your location. Please try again.'));
      },{enableHighAccuracy:false,maximumAge:900000,timeout:10000});
    });
  }

  function forecastUrl(latitude,longitude){
    const params=new URLSearchParams({
      latitude:latitude.toFixed(2),
      longitude:longitude.toFixed(2),
      current:'temperature_2m,apparent_temperature,relative_humidity_2m,weather_code',
      daily:'weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max',
      timezone:'auto',
      forecast_days:'7'
    });
    return `https://api.open-meteo.com/v1/forecast?${params}`;
  }

  function validNumber(value){
    return typeof value==='number'&&Number.isFinite(value);
  }

  function appendText(parent,tag,className,text){
    const element=document.createElement(tag);
    if(className)element.className=className;
    element.textContent=text;
    parent.append(element);
    return element;
  }

  function renderForecast(data){
    const current=data.current;
    const daily=data.daily;
    const times=daily?.time;
    const maximums=daily?.temperature_2m_max;
    const minimums=daily?.temperature_2m_min;
    const codes=daily?.weather_code;
    if(!current||!validNumber(current.temperature_2m)
      ||!validNumber(current.apparent_temperature)
      ||!validNumber(current.relative_humidity_2m)
      ||!Array.isArray(times)||!times.length
      ||!Array.isArray(maximums)||!Array.isArray(minimums)||!Array.isArray(codes)){
      throw new Error('The weather service returned incomplete forecast data. Please try again later.');
    }

    const days=Math.min(7,times.length,maximums.length,minimums.length,codes.length);
    if(!days||Array.from({length:days},(_,index)=>
      !validNumber(maximums[index])||!validNumber(minimums[index])).some(Boolean)){
      throw new Error('The weather service returned incomplete daily temperatures. Please try again later.');
    }

    const currentCode=validNumber(current.weather_code)?current.weather_code:null;
    weatherFields.currentIcon.textContent=weatherIcons[currentCode]||'🌡️';
    weatherFields.currentTemperature.textContent=`${Math.round(current.temperature_2m)}°C`;
    weatherFields.currentCondition.textContent=weatherDescriptions[currentCode]||'Weather conditions unavailable';
    weatherFields.currentFeelsLike.textContent=`Feels like ${Math.round(current.apparent_temperature)}°C`;
    weatherFields.currentHumidity.textContent=`${Math.round(current.relative_humidity_2m)}%`;

    weatherFields.forecastGrid.replaceChildren();
    let hotDays=0;
    const dateFormatter=new Intl.DateTimeFormat(undefined,{weekday:'short',month:'short',day:'numeric'});
    for(let index=0;index<days;index+=1){
      const high=maximums[index];
      const low=minimums[index];
      const code=validNumber(codes[index])?codes[index]:null;
      const isHot=high>=30;
      if(isHot)hotDays+=1;
      const card=document.createElement('article');
      card.className=`weather-forecast-day${isHot?' is-hot':''}`;
      const date=new Date(`${times[index]}T12:00:00`);
      appendText(card,'strong','weather-forecast-date',
        Number.isNaN(date.getTime())?times[index]:dateFormatter.format(date));
      appendText(card,'span','weather-forecast-icon',weatherIcons[code]||'🌡️');
      appendText(card,'span','weather-forecast-condition',
        weatherDescriptions[code]||'Conditions unavailable');
      appendText(card,'strong','weather-forecast-temperatures',
        `${Math.round(high)}° / ${Math.round(low)}°C`);

      const probability=daily.precipitation_probability_max?.[index];
      const rain=validNumber(probability)?`${Math.round(probability)}%`:'—';
      appendText(card,'span','weather-forecast-rain',`Rain chance ${rain}`);
      if(isHot)appendText(card,'span','weather-heat-label','Cooling may be useful');
      weatherFields.forecastGrid.append(card);
    }

    weatherFields.hotSummary.textContent=hotDays
      ?`${hotDays} of the next ${days} days reach 30°C or higher. Cooling appliances may be relevant on those days; their estimates below use your saved schedules.`
      :`No days in the next ${days} are forecast to reach 30°C. Appliance estimates below are still based on your saved schedules.`;
    weatherFields.currentCard.hidden=false;
    weatherFields.forecastPanel.hidden=false;
  }

  weatherPlannerButton.addEventListener('click',async()=>{
    weatherPlannerButton.disabled=true;
    showStatus('Requesting your approximate location…','loading');
    try{
      const position=await requestLocation();
      showStatus('Loading the 7-day local forecast…','loading');
      const response=await fetch(forecastUrl(position.coords.latitude,position.coords.longitude),{
        headers:{Accept:'application/json'}
      });
      if(!response.ok){
        throw new Error('The weather service is temporarily unavailable. Please try again later.');
      }
      renderForecast(await response.json());
      showStatus('Forecast loaded. Weather data may differ from local conditions.','success');
    }catch(error){
      showStatus(error instanceof Error?error.message:'Could not load the local forecast. Please try again.','error');
    }finally{
      weatherPlannerButton.disabled=false;
    }
  });
}
