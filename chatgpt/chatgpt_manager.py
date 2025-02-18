import openai
from utils.custom_default_dict import CustomDefaultDict

class ChatGPTManager:
    def __init__(self, org_key: str, api_key: str, personality: str, instructions: str):
        self.client = openai.OpenAI(organization=org_key, api_key=api_key)

        # returns an argument and adds it to dict if no value for the key is found
        self.message_history = CustomDefaultDict(
            [
                {"role": "developer", "content": [
                    {"type": "text", "text": personality},
                    {"type": "text", "text": instructions}
                ]}
            ]
        )

    def send_request(self, chat_id):
        try:
            response = self.client.chat.completions.create(
                model="gpt-4o",
                messages=self.message_history.get(chat_id),
                max_tokens=150
            )

            return response
        except openai.RateLimitError as e:
            print("Got an error, please resubmit your request.")
            print(e)

    def update_message_history(self, message_type, text, chat_id):
        if message_type == 'incoming':
            self.message_history[chat_id].append(
                {"role": "user", "content": [
                    {"type": "text", "text": text},
                ]}
            )
        elif message_type == 'outgoing':
            self.message_history[chat_id].append(
                {"role": "assistant", "content": [
                    {"type": "text", "text": text},
                ]}
            )

    @staticmethod
    def preprocess_for_sending(cgpt_response):
        return cgpt_response.choices[0].message.content

    @staticmethod
    def get_request_params(params: dict[str: any]):
        departure = params.get("departure")
        country = params.get("country")
        date_from = params.get("date_from")
        date_to = params.get("date_to")
        nights_from = params.get("nights_from")
        nights_to = params.get("nights_to")
        adults = params.get("adults")
        child = params.get("child")
        child_age_1 = params.get("child_age_1")
        child_age_2 = params.get("child_age_2")
        child_age_3 = params.get("child_age_3")
        min_budget = params.get("min_budget")
        max_budget = params.get("max_budget")

        return departure, country, date_from, date_to, nights_from, nights_to, adults, child, child_age_1, child_age_2, child_age_3, min_budget, max_budget



# section above is for testing purposes only
if __name__ == '__main__':
    from utils.config_reader import ConfigReader

    config = ConfigReader(config_rel_path='resources/config.yaml').get_config()

    chatgpt_manager = ChatGPTManager(
        org_key=config.get('ORG_KEY_CHATGPT'),
        api_key=config.get('API_KEY_CHATGPT'),
        personality=config.get('PERSONALITY'),
        instructions=config.get('INSTRUCTIONS')
    )

    cgpt_response_data = chatgpt_manager.send_request()
    print(chatgpt_manager.preprocess_for_sending(cgpt_response_data))